"""Transactional mail queue. Never perform network I/O from a web request."""

import uuid
from datetime import timedelta
from urllib.parse import urlsplit
from .configuration import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from accounts.models import User
from accounts.permissions import is_support
from tickets.rich_text import IssueHTML
from .models import EmailProof, OutboundMail, RateWindow, SENSITIVE_MAIL_KINDS


def portal_url(path, *, mail_settings=None):
    config = mail_settings or settings.snapshot()
    url = urlsplit(config.PORTAL_BASE_URL)
    if url.username or url.password or url.query or url.fragment or url.path not in ('', '/'):
        raise ValidationError('Configure a portal origin without a path or credentials.')
    local_mail = config.DEBUG or getattr(config, 'ALLOW_LOCAL_HTTP_MAIL', False)
    if url.scheme != 'https' and not (
        local_mail and url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1'}
    ):
        raise ValidationError('Email links require an HTTPS portal URL.')
    if not url.hostname:
        raise ValidationError('Configure the portal URL.')
    return config.PORTAL_BASE_URL + path


def unique_user(address):
    users = list(User.objects.filter(is_active=True, email__iexact=address.strip()).exclude(email='')[:2])
    return users[0] if len(users) == 1 else None


def verified(user):
    owner = unique_user(user.email) if user.email else None
    return bool(
        owner and owner.pk == user.pk and EmailProof.objects.filter(user=user, address__iexact=user.email).exists()
    )


@transaction.atomic
def allow_request(value):
    key = salted_hmac('mail-rate', value).hexdigest()
    now = timezone.now()
    RateWindow.objects.get_or_create(key=key, defaults={'expires_at': now + timedelta(minutes=15)})
    row = RateWindow.objects.select_for_update().get(key=key)
    if row.expires_at <= now:
        row.count, row.expires_at = 0, now + timedelta(minutes=15)
    if row.count >= 5:
        return False
    row.count += 1
    row.save()
    return True


def enqueue(user, kind, key, subject, body, *, ticket=None, message=None, expires_at=None, recipient=None):
    if not settings.PORTAL_MAIL_ENABLED:
        return None
    recipient = user.email if recipient is None else recipient
    validate_email(recipient)
    validate_email(settings.MAIL_FROM)
    return OutboundMail.objects.get_or_create(
        dedup_key=key,
        defaults={
            'kind': kind,
            'user': user,
            'ticket': ticket,
            'message': message,
            'recipient': recipient,
            'subject': subject[:255],
            'body': body,
            'rfc_message_id': f'<{uuid.uuid4().hex}@{settings.MAIL_FROM.rsplit("@", 1)[1]}>',
            'expires_at': expires_at,
        },
    )[0]


def _addresses(values):
    result = []
    for value in values:
        address = (value or '').strip().casefold()
        try:
            validate_email(address)
        except ValidationError:
            continue
        if address not in result:
            result.append(address)
    return result


def _verification_eligible(row, user=None):
    if user is None:
        user = row.user
    if not user or not user.is_active or row.ticket_id:
        return False
    owner = unique_user(row.recipient)
    return bool(owner and owner.pk == user.pk)


@transaction.atomic
def queue_verification(user):
    from django.core import signing
    from django.urls import reverse

    if not settings.PORTAL_MAIL_ENABLED:
        return None
    user = User.objects.get(pk=user.pk)
    if not user.is_active:
        return None
    address = user.email.strip().casefold()
    if not _addresses([address]) or unique_user(address) is None:
        return None
    if EmailProof.objects.filter(user=user, address__iexact=address).exists():
        return None
    # A separate lock avoids reversing the ticket workflow's user-then-ticket lock order.
    lock_key = salted_hmac('verification-lock', f'{user.pk}:{address}').hexdigest()
    RateWindow.objects.get_or_create(key=lock_key, defaults={'expires_at': timezone.now() + timedelta(hours=1)})
    RateWindow.objects.select_for_update().get(key=lock_key)
    existing = (
        OutboundMail.objects.filter(
            user=user, kind='verify', ticket__isnull=True, recipient__iexact=address, expires_at__gt=timezone.now()
        )
        .exclude(status='cancelled')
        .order_by('-created_at')
    )
    for candidate in existing:
        if _verification_eligible(candidate, user):
            return candidate
    payload = {'user': user.pk, 'email': address}
    token = signing.dumps(payload, salt='email-verification')
    return enqueue(
        user,
        'verify',
        'verify:' + uuid.uuid4().hex,
        'Aureus - SAP B1 Support Portal - Email Verification',
        'Dear Valued User,\n\nWelcome to the Aureus Support Portal!\n\n'
        'To activate your account, please click on the link below to verify your email address.\n\n'
        + portal_url(reverse('verify_email', kwargs={'token': token}))
        + '\n\nOnce your account is activated, you will be able to access our Support Portal to:\n\n'
        '- Submit support requests and report system issues.\n'
        '- Track the status of your support tickets.\n'
        '- Communicate with our support team.\n'
        '- View your support ticket history.\n\n'
        'If you encounter any difficulties activating your account, please contact our support team for assistance.\n\n'
        'This link expires in one hour. Sign in to your account to complete verification.\n'
        'Please use the Support Portal to contact our team. Do not reply to this email.',
        recipient=address,
        expires_at=timezone.now() + timedelta(hours=1),
    )


def queue_email_alert(user, previous_address, *, pending=False):
    if not settings.PORTAL_MAIL_ENABLED or not previous_address:
        return None
    body = (
        (
            'A request to change your support portal primary email was submitted. '
            'At the time of the request, the change was pending verification of the new address.'
        )
        if pending
        else 'Your support portal primary email was changed.'
    )
    return enqueue(
        user,
        'email_alert',
        f'email-alert:{user.email_change_token if pending else uuid.uuid4()}',
        'Support portal email change requested' if pending else 'Support portal email changed',
        body
        + (
            '\n\nIf you did not request this change, contact your portal administrator immediately. '
            'Do not reply to this email.'
        ),
        recipient=previous_address.strip().casefold(),
        expires_at=timezone.now() + timedelta(days=7),
    )


@transaction.atomic
def queue_email_change(user):
    from django.core import signing
    from django.urls import reverse

    if not settings.PORTAL_MAIL_ENABLED or not settings.MAIL_SMTP_HOST:
        raise ValidationError('Email delivery must be configured before changing your primary email.')
    address = user.pending_email.strip().casefold()
    validate_email(address)
    if not user.email_change_token:
        raise ValidationError('Request a new primary email change.')
    auth = user.get_session_auth_hash()
    token = signing.dumps(
        {
            'user': user.pk,
            'email': address,
            'current_email': user.email.casefold(),
            'change': str(user.email_change_token),
            'auth': auth,
        },
        salt='email-verification',
    )
    row = enqueue(
        user,
        'email_change',
        f'email-change:{user.email_change_token}:{auth}',
        'Confirm your new support portal email',
        'Sign in to your existing account and confirm this primary email change within one hour:\n'
        + portal_url(reverse('verify_email', kwargs={'token': token}))
        + '\n\nYour current primary email stays unchanged until you confirm. Do not reply to this email.',
        recipient=address,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    queue_email_alert(user, user.email, pending=True)
    return row


def _event_recipients(event, audience, ticket):
    customer_reply = event.kind in {'public_reply', 'solution_rejected'} and event.actor_id == ticket.requester_id
    if audience == 'customer':
        if not ticket.requester.is_active or event.kind == 'reassigned':
            return []
        addresses = _addresses(ticket.notification_emails)
        if customer_reply:
            excluded = {(ticket.requester.email or '').strip().casefold(), ticket.contact_email.strip().casefold()}
            addresses = [address for address in addresses if address not in excluded]
        return addresses
    owner = ticket.owner
    owner_address = owner.email if owner and is_support(owner) else ''
    support = getattr(settings, 'MAIL_SUPPORT_ADDRESS', '')
    if event.kind == 'reassigned':
        return _addresses([owner_address]) if ticket.owner_id == event.after.get('owner_id') else []
    if event.kind in {'auto_closed', 'duplicate_closed'}:
        return _addresses([owner_address, support])
    if event.kind in {'created', 'solution_confirmed', 'solution_rejected'} or customer_reply:
        return _addresses([owner_address or support])
    if event.after.get('auto_claimed'):
        return _addresses([owner_address]) if ticket.owner_id == event.actor_id else []
    return []


@transaction.atomic
def notify(event, message=None):
    """Queue at most one email per audience, in the ticket action's transaction."""
    ticket = event.ticket
    if ticket.status != ticket.Status.SOLUTION_GIVEN:
        OutboundMail.objects.filter(
            ticket=ticket, status='pending', event__kind__in=['reminder_stage2', 'reminder_stage3']
        ).update(status='cancelled', body='', raw_mime=b'', last_error='Solution period ended.')
    kinds = {
        'created',
        'reassigned',
        'public_reply',
        'solution_confirmed',
        'solution_rejected',
        'auto_closed',
        'duplicate_closed',
        'reminder_stage2',
        'reminder_stage3',
    }
    if not settings.PORTAL_MAIL_ENABLED or event.kind not in kinds:
        return
    if message and message.visibility != 'public':
        return
    configuration_error = ''
    try:
        url = portal_url(f'/tickets/{ticket.pk}/')
        validate_email(settings.MAIL_FROM)
    except (ValidationError, ValueError):
        url = '[portal-link-unconfigured]'
        configuration_error = 'Configure a valid MAIL_FROM and secure portal URL before retrying.'
    labels = {
        'created': 'Your support case has been created.',
        'reassigned': 'This case has been assigned to you.',
        'solution_confirmed': 'The customer confirmed the solution.',
        'solution_rejected': 'The solution needs further support.',
        'auto_closed': 'This case has been closed.',
        'duplicate_closed': 'This case was closed as a duplicate.',
        'reminder_stage2': 'Please review the proposed solution before the deadline.',
        'reminder_stage3': 'Final reminder: please confirm or reject the proposed solution before the deadline.',
    }
    content = (
        (IssueHTML(message.body).plain if message.body_format == 'html' else message.body)
        if message
        else labels.get(event.kind, 'Your case has been updated.')
    )
    reminder = event.kind.startswith('reminder_stage')
    if reminder and ticket.solution_expires_at and not message:
        deadline = timezone.localtime(ticket.solution_expires_at).strftime('%d %b %Y at %H:%M')
        content = (
            f'Please respond in the support portal by {deadline} ({timezone.get_current_timezone_name()}). '
            'If no action is taken by then, this case will be closed automatically.'
        )
    body = f'{ticket.reference}: {ticket.subject}\nStatus: {ticket.get_status_display()}\n'
    if ticket.entity_name:
        body += f'Company: {ticket.entity_name}\n'
    if ticket.solution_expires_at and not reminder and event.kind != 'auto_closed':
        body += f'Solution deadline: {timezone.localtime(ticket.solution_expires_at).isoformat()}\n'
    elif event.before.get('solution_expires_at') and event.kind != 'auto_closed':
        body += f'Solution deadline: {event.before["solution_expires_at"]}\n'
    action = (
        'View this case in the support portal:'
        if event.kind == 'auto_closed'
        else 'Use the support portal to view this case and reply:'
    )
    body += (
        f'\n{content}\n\n{action}\n{url}\n\n'
        'Do not reply to this email. Replies are not added to your case automatically.\n'
        'Do not share passwords in messages or uploaded files.'
    )
    for audience in ['customer', 'staff']:
        recipients = _event_recipients(event, audience, ticket)
        if not recipients:
            continue
        user = ticket.requester if audience == 'customer' else None
        audience_body = body
        if audience == 'customer' and not verified(ticket.requester):
            audience_body += (
                '\n\nThe account owner should verify their primary account email using the separate verification email.'
                ' Ticket notifications will continue while verification is pending.'
            )
            if not configuration_error:
                queue_verification(ticket.requester)
        previous = (
            OutboundMail.objects.filter(ticket=ticket, audience=audience, status='sent').order_by('-sent_at').first()
        )
        row, created = OutboundMail.objects.get_or_create(
            event=event,
            audience=audience,
            defaults={
                'dedup_key': f'event:{event.pk}:{audience}',
                'kind': 'notification',
                'user': user,
                'ticket': ticket,
                'message': message,
                'recipient': recipients[0],
                'cc': recipients[1:],
                'subject': f'[{ticket.reference}] {ticket.subject}'[:255],
                'body': audience_body,
                'rfc_message_id': f'<{uuid.uuid4().hex}@portal.invalid>',
                'in_reply_to': previous.rfc_message_id if previous else '',
                'status': 'failed' if configuration_error else 'pending',
                'last_error': configuration_error,
                'expires_at': ticket.solution_expires_at if event.kind.startswith('reminder_stage') else None,
            },
        )
        if created and configuration_error:
            alert_delivery_failure(row)


def queue_case(ticket, message=None):
    # Compatibility for existing callers; actions now supply their persistent event directly.
    if message:
        row = OutboundMail.objects.filter(message=message, event__isnull=False).first()
        event = row.event if row else None
    else:
        event = ticket.events.filter(kind='created').first()
    if event and not OutboundMail.objects.filter(ticket=ticket, message=message, kind__in=['ack', 'reply']).exists():
        notify(event, message)


def _failure_recipients(ticket):
    if ticket and ticket.owner and is_support(ticket.owner) and _addresses([ticket.owner.email]):
        return _addresses([ticket.owner.email])
    for admin in User.objects.filter(is_active=True, is_superuser=True).exclude(email='').order_by('pk'):
        if _addresses([admin.email]):
            return _addresses([admin.email])
    return []


def alert_delivery_failure(row):
    if row.kind == 'failure':
        return
    recipients = _failure_recipients(row.ticket)
    if not recipients:
        return
    try:
        url = portal_url('/settings/email/')
    except (ValidationError, ValueError):
        url = 'Open Settings > Email in the support portal.'
    context = f'{row.ticket.reference}\nStatus: {row.ticket.get_status_display()}\n' if row.ticket else ''
    if row.ticket and row.ticket.solution_expires_at:
        context += f'Solution deadline: {timezone.localtime(row.ticket.solution_expires_at).isoformat()}\n'
    OutboundMail.objects.get_or_create(
        dedup_key=f'failure:{row.pk}',
        defaults={
            'kind': 'failure',
            'audience': 'staff',
            'ticket': row.ticket,
            'recipient': recipients[0],
            'subject': f'Notification delivery needs attention{": " + row.ticket.reference if row.ticket else ""}',
            'body': (
                f'{context}\nAn email could not be delivered or its delivery is uncertain. '
                'Review the email dashboard before retrying.\n'
                f'{url}\n\nDo not reply to this email.'
            ),
            'rfc_message_id': f'<{uuid.uuid4().hex}@portal.invalid>',
        },
    )


def queue_welcome(user, password):
    # The admin can share this same password without waiting for mail delivery.
    return OutboundMail.objects.get_or_create(
        dedup_key=f'welcome:{user.pk}',
        defaults={
            'kind': 'welcome',
            'user': user,
            'recipient': user.email,
            'subject': 'Your support portal account',
            'body': (
                'Your support portal account is ready.\n\nUsername: '
                f'{user.username}\nTemporary password: {password}\n\n'
                'You must change this password when you first sign in. '
                'Complete your profile in Settings.'
            ),
            'expires_at': timezone.now() + timedelta(days=7),
            'rfc_message_id': f'<{uuid.uuid4().hex}@support.invalid>',
        },
    )[0]


def _reminder_due(event, ticket):
    from tickets.models import CasePolicy

    policy = CasePolicy.objects.filter(pk=1).first()
    days = getattr(policy, f'{event.kind}_days', 0)
    if not (
        days
        and ticket.status == ticket.Status.SOLUTION_GIVEN
        and not ticket.archived_at
        and ticket.solution_expires_at
        and ticket.resolved_at
        and str(ticket.solution_cycle) == event.after.get('solution_cycle')
    ):
        return False
    due = ticket.solution_expires_at - timedelta(days=days)
    return ticket.resolved_at < due <= timezone.now() < ticket.solution_expires_at


def _notification_eligible(row):
    if not row.ticket_id or not row.event_id or row.event.ticket_id != row.ticket_id:
        return False
    if row.event.kind.startswith('reminder_stage') and not _reminder_due(row.event, row.ticket):
        return False
    # Never add a new contact to a previously queued conversation.
    current = _event_recipients(row.event, row.audience, row.ticket)
    recipients = [address for address in _addresses([row.recipient, *row.cc]) if address in current]
    if not recipients:
        return False
    row.recipient, row.cc = recipients[0], recipients[1:]
    return True


def _failure_eligible(row):
    recipients = _failure_recipients(row.ticket)
    if not recipients:
        return False
    row.recipient, row.cc = recipients[0], []
    return True


def _email_change_eligible(row):
    user = row.user
    return bool(
        user
        and user.is_active
        and not row.ticket_id
        and user.pending_email
        and user.pending_email.casefold() == row.recipient.casefold() != user.email.casefold()
        and row.dedup_key == f'email-change:{user.email_change_token}:{user.get_session_auth_hash()}'
        and not User.objects.filter(email__iexact=row.recipient).exclude(pk=user.pk).exists()
    )


def _email_alert_eligible(row):
    # A security notice goes to the previous address even after an account change.
    return bool(row.user_id and not row.ticket_id and _addresses([row.recipient]))


def _account_eligible(row):
    user = row.user
    return bool(user and user.is_active and user.email.casefold() == row.recipient.casefold())


def _legacy_case_eligible(row):
    ticket = row.ticket
    if not (row.user and row.user.is_active and ticket):
        return False
    if row.user_id == ticket.requester_id:
        return row.recipient.casefold() in ticket.notification_emails
    return row.kind == 'ack' and row.user_id == ticket.created_by_id and _account_eligible(row)


def _welcome_eligible(row):
    if not _account_eligible(row):
        return False
    if not row.body:
        # Legacy invites are populated under a user lock just before delivery.
        return not row.user.has_usable_password()
    prefix = 'Temporary password: '
    password = next((line.removeprefix(prefix) for line in row.body.splitlines() if line.startswith(prefix)), '')
    return bool(password and row.user.check_password(password))


_ELIGIBILITY = {
    'notification': _notification_eligible,
    'failure': _failure_eligible,
    'verify': _verification_eligible,
    'email_change': _email_change_eligible,
    'email_alert': _email_alert_eligible,
    'reset': _account_eligible,
    'welcome': _welcome_eligible,
    'ack': _legacy_case_eligible,
    'reply': _legacy_case_eligible,
}


def _cancel(row):
    row.status, row.last_error = 'cancelled', 'Expired or recipient no longer eligible.'
    row.body, row.raw_mime = '', b''
    row.save()


def _prepare_notification(row):
    try:
        link = portal_url(f'/tickets/{row.ticket_id}/')
        validate_email(settings.MAIL_FROM)
    except (ValidationError, ValueError):
        row.status, row.last_error = 'failed', 'Configure a valid MAIL_FROM and secure portal URL before retrying.'
        row.save()
        alert_delivery_failure(row)
        return False
    row.body = row.body.replace('[portal-link-unconfigured]', link)
    if row.audience == 'customer' and not verified(row.ticket.requester):
        queue_verification(row.ticket.requester)
    return True


def _prepare_welcome(row):
    validate_email(settings.MAIL_FROM)
    if not row.body:
        from django.utils.crypto import get_random_string

        row.user = User.objects.select_for_update().get(pk=row.user_id)
        if not _welcome_eligible(row):
            _cancel(row)
            return False
        password = get_random_string(20)
        row.user.set_password(password)
        row.user.must_change_password = True
        row.user.save(update_fields=['password', 'must_change_password'])
        row.body = (
            f'Your support portal account is ready.\n\nUsername: {row.user.username}\n'
            f'Temporary password: {password}\nSign in: {portal_url("/accounts/login/")}\n\n'
            'You must change this password when you first sign in. You can complete your profile in Settings.'
        )
        row.expires_at = timezone.now() + timedelta(days=7)
        row.rfc_message_id = f'<{uuid.uuid4().hex}@{settings.MAIL_FROM.rsplit("@", 1)[1]}>'
    else:
        row.body = '\n'.join(
            f'Username: {row.user.username}' if line.startswith('Username: ') else line
            for line in row.body.splitlines()
        )
        if 'Sign in: ' not in row.body:
            row.body += f"\n\nSign in: {portal_url('/accounts/login/')}"
    return True


@transaction.atomic
def _recover_interrupted(limit):
    # A crashed in-flight delivery may have reached SMTP. Never blindly resend it.
    interrupted = (
        OutboundMail.objects.select_for_update(skip_locked=True, of=('self',))
        .select_related('ticket__owner')
        .defer('raw_mime', 'body')
        .filter(status='sending', next_attempt_at__lt=timezone.now() - timedelta(minutes=5))
        .order_by('next_attempt_at')[:limit]
    )
    for row in interrupted:
        row.status, row.last_error = 'uncertain', 'Worker interrupted; delivery may have succeeded.'
        row.save(update_fields=['status', 'last_error'])
        alert_delivery_failure(row)


def _deliver(row):
    from .transport import DeliveryFailure, prepare_sent_copy, send

    try:
        raw = send(row)
    except DeliveryFailure as error:
        row.status = 'uncertain' if error.uncertain else 'pending' if error.retry and row.attempts < 5 else 'failed'
        row.last_error = str(error)
        row.next_attempt_at = timezone.now() + timedelta(minutes=min(60, 2**row.attempts))
    except Exception:
        row.status, row.last_error = 'uncertain', 'Delivery could not be confirmed. Review before retrying.'
    else:
        row.status, row.sent_at, row.last_error = 'sent', timezone.now(), ''
        prepare_sent_copy(row, raw)
        if row.kind in SENSITIVE_MAIL_KINDS:
            row.body = ''

    # Commit terminal state and its deduplicated notice together. No historical sweep.
    with transaction.atomic():
        saved = OutboundMail.objects.filter(pk=row.pk, status='sending').update(
            status=row.status,
            sent_at=row.sent_at,
            last_error=row.last_error,
            next_attempt_at=row.next_attempt_at,
            body=row.body,
            raw_mime=row.raw_mime,
            sent_sync_status=row.sent_sync_status,
            sent_sync_next_attempt_at=row.sent_sync_next_attempt_at,
        )
        if saved and row.status in {'failed', 'uncertain'}:
            alert_delivery_failure(row)
    return bool(saved and row.status == 'sent')


def process_outbox(limit=25):
    expired = OutboundMail.objects.filter(kind__in=SENSITIVE_MAIL_KINDS, expires_at__lte=timezone.now())
    expired.exclude(body='', raw_mime=b'').update(body='', raw_mime=b'')
    expired.filter(sent_sync_status__in=['pending', 'failed', 'syncing']).update(sent_sync_status='expired')
    if not settings.PORTAL_MAIL_ENABLED:
        return 0
    _recover_interrupted(limit)
    sent = 0
    for _ in range(limit):
        with transaction.atomic():
            row = (
                OutboundMail.objects.select_for_update(skip_locked=True, of=('self',))
                .select_related('user', 'event', 'ticket__requester', 'ticket__owner')
                .filter(status='pending', next_attempt_at__lte=timezone.now())
                .order_by('created_at')
                .first()
            )
            if row is None:
                break
            eligible = _ELIGIBILITY.get(row.kind)
            if (row.expires_at and row.expires_at <= timezone.now()) or eligible is None or not eligible(row):
                _cancel(row)
                continue
            if row.kind in SENSITIVE_MAIL_KINDS:
                row.cc = []
            if row.kind == 'notification' and not _prepare_notification(row):
                continue
            if row.kind == 'welcome':
                if not settings.MAIL_SMTP_HOST:
                    break
                if not _prepare_welcome(row):
                    continue
            signature = '\n\nBest Regards,\nAureus Support Team'
            row.body = row.body.removesuffix(signature)
            if row.kind in SENSITIVE_MAIL_KINDS or (row.ticket_id and row.ticket.owner_id is None):
                row.body += signature
            row.status, row.next_attempt_at = 'sending', timezone.now()
            row.attempts += 1
            row.save()
        if _deliver(row):
            sent += 1
    RateWindow.objects.filter(expires_at__lt=timezone.now() - timedelta(days=1)).delete()
    return sent
