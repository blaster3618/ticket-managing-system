"""Transactional mail queue. Never perform network I/O from a web request."""
import uuid
from datetime import timedelta
from urllib.parse import urlsplit
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from accounts.models import User
from tickets.rich_text import IssueHTML
from .models import EmailProof, OutboundMail, RateWindow


def portal_url(path):
    url = urlsplit(settings.PORTAL_BASE_URL)
    if url.username or url.password or url.query or url.fragment or url.path not in ('', '/'):
        raise ValidationError('Configure a portal origin without a path or credentials.')
    if url.scheme != 'https' and not (settings.DEBUG and url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1'}):
        raise ValidationError('Email links require an HTTPS portal URL.')
    if not url.hostname: raise ValidationError('Configure the portal URL.')
    return settings.PORTAL_BASE_URL + path


def unique_user(address):
    users = list(User.objects.filter(is_active=True, email__iexact=address.strip()).exclude(email='')[:2])
    return users[0] if len(users) == 1 else None


def verified(user):
    owner = unique_user(user.email) if user.email else None
    return bool(owner and owner.pk == user.pk and
                EmailProof.objects.filter(user=user, address__iexact=user.email).exists())


@transaction.atomic
def allow_request(value):
    key = salted_hmac('mail-rate', value).hexdigest()
    now = timezone.now()
    RateWindow.objects.get_or_create(key=key, defaults={'expires_at':now + timedelta(minutes=15)})
    row = RateWindow.objects.select_for_update().get(key=key)
    if row.expires_at <= now:
        row.count, row.expires_at = 0, now + timedelta(minutes=15)
    if row.count >= 5: return False
    row.count += 1
    row.save()
    return True


def enqueue(user, kind, key, subject, body, *, ticket=None, message=None, expires_at=None):
    if not settings.PORTAL_MAIL_ENABLED: return None
    validate_email(user.email)
    validate_email(settings.MAIL_FROM)
    return OutboundMail.objects.get_or_create(dedup_key=key, defaults={
        'kind':kind, 'user':user, 'ticket':ticket, 'message':message,
        'recipient':user.email, 'subject':subject[:255], 'body':body,
        'rfc_message_id':f'<{uuid.uuid4().hex}@{settings.MAIL_FROM.rsplit("@",1)[1]}>',
        'expires_at':expires_at,
    })[0]


def queue_case(ticket, message=None):
    if not settings.PORTAL_MAIL_ENABLED: return
    requester = User.objects.get(pk=ticket.requester_id)
    if not verified(requester): return
    if message and (message.visibility != 'public' or message.author_id == ticket.requester_id): return
    # Explicit public fields only. Case identity overrides never choose the recipient.
    url = portal_url(f'/tickets/{ticket.pk}/')
    text = (IssueHTML(message.body).plain if message.body_format == 'html' else message.body) if message else 'We received your request. Our support team will review it.'
    body = f'{ticket.reference}: {ticket.subject}\n\n{text}\n\nView this case and its files: {url}\n\nReply to this email to add information. Do not send passwords.'
    item = enqueue(requester, 'reply' if message else 'ack',
                   f'reply:{message.pk}' if message else f'ack:{ticket.pk}',
                   f'[{ticket.reference}] {ticket.subject}', body, ticket=ticket, message=message)
    if item:
        previous = OutboundMail.objects.filter(ticket=ticket, status='sent').exclude(pk=item.pk).order_by('-sent_at').first()
        if previous:
            item.in_reply_to = previous.rfc_message_id
            item.save(update_fields=['in_reply_to'])


def queue_welcome(user, password):
    # The admin can share this same password without waiting for mail delivery.
    return OutboundMail.objects.get_or_create(dedup_key=f'welcome:{user.pk}', defaults={
        'kind': 'welcome', 'user': user, 'recipient': user.email,
        'subject': 'Your support portal account',
        'body': f'Your support portal account is ready.\n\nUsername: {user.username}\nTemporary password: {password}\n\nYou must change this password when you first sign in. Complete your profile in Settings.',
        'expires_at': timezone.now() + timedelta(days=7),
        'rfc_message_id': f'<{uuid.uuid4().hex}@support.invalid>',
    })[0]


def process_outbox(limit=25):
    from .transport import send, DeliveryFailure
    if not settings.PORTAL_MAIL_ENABLED:
        OutboundMail.objects.filter(kind__in=['reset','verify','welcome'],expires_at__lte=timezone.now()).exclude(body='').update(body='')
        return 0
    sent = 0
    # A crashed in-flight delivery may have reached SMTP. Never blindly resend it.
    OutboundMail.objects.filter(status='sending', next_attempt_at__lt=timezone.now()-timedelta(minutes=5)).update(status='uncertain',last_error='Worker interrupted; delivery may have succeeded.')
    for _ in range(limit):
        with transaction.atomic():
            row = OutboundMail.objects.select_for_update(skip_locked=True).filter(status='pending',next_attempt_at__lte=timezone.now()).order_by('created_at').first()
            if row is None: break
            user = User.objects.get(pk=row.user_id)
            if not user.is_active or user.email.casefold() != row.recipient.casefold() or (row.kind in {'ack','reply'} and not verified(user)) or (row.expires_at and row.expires_at <= timezone.now()):
                row.status, row.body, row.last_error = 'cancelled', '', 'Expired or recipient no longer eligible.'
                row.save(); continue
            if row.kind == 'welcome' and not row.body:
                if not settings.MAIL_SMTP_HOST:
                    break
                validate_email(settings.MAIL_FROM)
                login_url = portal_url('/accounts/login/')
                user = User.objects.select_for_update().get(pk=row.user_id)
                if user.has_usable_password():
                    row.status, row.last_error = 'cancelled', 'Account password already configured.'
                    row.save(); continue
                from django.utils.crypto import get_random_string
                password = get_random_string(20)
                user.set_password(password)
                user.must_change_password = True
                user.save(update_fields=['password', 'must_change_password'])
                row.body = f'Your support portal account is ready.\n\nUsername: {user.username}\nTemporary password: {password}\nSign in: {login_url}\n\nYou must change this password when you first sign in. You can complete your profile in Settings.'
                row.expires_at = timezone.now() + timedelta(days=7)
                row.rfc_message_id = f'<{uuid.uuid4().hex}@{settings.MAIL_FROM.rsplit("@", 1)[1]}>'
            if row.kind == 'welcome':
                password = next((line.removeprefix('Temporary password: ') for line in row.body.splitlines() if line.startswith('Temporary password: ')), '')
                if not password or not user.check_password(password):
                    row.status, row.body, row.last_error = 'cancelled', '', 'Password changed; use password reset for new access.'
                    row.save(); continue
                if not settings.MAIL_SMTP_HOST:
                    break
                validate_email(settings.MAIL_FROM)
                if 'Sign in: ' not in row.body:
                    row.body += f"\n\nSign in: {portal_url('/accounts/login/')}"
            row.status, row.next_attempt_at = 'sending', timezone.now()
            row.attempts += 1
            row.save()
        try:
            send(row)
        except DeliveryFailure as error:
            row.status = 'uncertain' if error.uncertain else 'pending' if error.retry and row.attempts < 5 else 'failed'
            row.last_error = str(error)
            row.next_attempt_at = timezone.now() + timedelta(minutes=min(60, 2 ** row.attempts))
        except Exception:
            row.status, row.last_error = 'uncertain', 'Delivery could not be confirmed. Review before retrying.'
        else:
            row.status, row.sent_at, row.last_error = 'sent', timezone.now(), ''
            if row.kind in {'reset','verify','welcome'}: row.body = ''
            sent += 1
        OutboundMail.objects.filter(pk=row.pk).update(status=row.status, sent_at=row.sent_at,
            last_error=row.last_error, next_attempt_at=row.next_attempt_at, body=row.body)
    OutboundMail.objects.filter(kind__in=['reset','verify','welcome'],expires_at__lte=timezone.now()).exclude(body='').update(body='')
    RateWindow.objects.filter(expires_at__lt=timezone.now()-timedelta(days=1)).delete()
    return sent
