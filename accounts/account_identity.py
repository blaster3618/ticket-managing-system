"""Keep account identity and its matching notification contacts consistent."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import User


def identity_conflict(error):
    name = getattr(getattr(error.__cause__, 'diag', None), 'constraint_name', None)
    field = {
        'user_username_ci_uniq': 'username',
        'accounts_user_username_key': 'username',
        'user_email_ci_uniq': 'email address',
    }.get(name)
    return ValidationError(f'An account already uses this {field}.') if field else None


def validate_identity(field, value, user_id=None):
    if value and User.objects.filter(**{field + '__iexact': value}).exclude(pk=user_id).exists():
        label = 'email address' if field == 'email' else 'username'
        raise ValidationError(f'An account already uses this {label}.')
    return value


def lock_identity(*, username='', email=''):
    """Call inside a transaction, after locking any existing user."""
    from mail_integration.models import RateWindow

    keys = sorted(
        salted_hmac('account-identity', f'{field}:{value.casefold()}').hexdigest()
        for field, value in (('username', username), ('email', email))
        if value
    )
    for key in keys:
        RateWindow.objects.get_or_create(key=key, defaults={'expires_at': timezone.now()})
        RateWindow.objects.select_for_update().get(key=key)


def cancel_identity_mail(user, kinds=('verify', 'reset', 'email_change')):
    from mail_integration.models import OutboundMail

    OutboundMail.objects.filter(user=user, kind__in=kinds, status__in=['pending', 'failed', 'uncertain']).update(
        status='cancelled', body='', raw_mime=b'', last_error='Account identity changed.', sent_sync_status='cancelled'
    )


@transaction.atomic
def sync_email_contacts(user, previous_address):
    """Call within the primary-email change transaction, with the user locked no_key=True."""
    from mail_integration.models import OutboundMail
    from tickets.models import Ticket, TicketEvent
    from .audit import current_actor

    previous_address = (previous_address or '').strip().casefold()
    address = user.email.strip().casefold()
    if not previous_address or previous_address == address:
        return
    case_ids = []
    for ticket in (
        Ticket.objects.select_for_update(no_key=True)
        .filter(requester=user, contact_details__email__iexact=previous_address)
        .order_by('pk')
    ):
        ticket.contact_details = {**ticket.contact_details, 'email': address}
        ticket.version += 1
        ticket.internal_updated_at = timezone.now()
        ticket.save(update_fields=['contact_details', 'version', 'internal_updated_at'])
        TicketEvent.objects.create(
            ticket=ticket,
            actor=current_actor.get() or user,
            kind='email_synchronized',
            visibility='internal',
            before={'email': previous_address},
            after={'email': address},
        )
        case_ids.append(ticket.pk)

    related = (
        Q(kind='notification', audience='customer', ticket_id__in=case_ids)
        | Q(kind__in=['ack', 'reply'], user=user, ticket_id__in=case_ids)
        | Q(kind='notification', audience='staff', ticket__owner=user)
        | (Q(kind='ack', user=user, ticket__created_by=user) & ~Q(ticket__requester=user))
        | (Q(kind='welcome', user=user) & ~Q(body=''))
    )
    # In-flight and uncertain messages may already have reached SMTP; never rewrite them.
    rows = (
        OutboundMail.objects.select_for_update(of=('self',))
        .filter(related, status__in=['pending', 'failed'])
        .order_by('pk')
    )
    for row in rows:
        recipients = [(value or '').strip().casefold() for value in [row.recipient, *row.cc]]
        if previous_address not in recipients:
            continue
        recipients = list(dict.fromkeys(address if value == previous_address else value for value in recipients))
        recipients = [value for value in recipients if value]
        if recipients:
            row.recipient, row.cc = recipients[0], recipients[1:]
        else:
            row.status, row.body, row.last_error = 'cancelled', '', 'Account email removed.'
        row.raw_mime = b''
        row.sent_sync_status, row.sent_sync_error = '', ''
        row.sent_sync_attempts, row.sent_synced_at = 0, None
        row.save(
            update_fields=[
                'recipient',
                'cc',
                'status',
                'body',
                'last_error',
                'raw_mime',
                'sent_sync_status',
                'sent_sync_error',
                'sent_sync_attempts',
                'sent_synced_at',
            ]
        )
