"""SMTP and IMAP transports with verified TLS and no credential logging."""

import imaplib
import smtplib
import ssl
from contextlib import suppress
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime
from urllib.parse import urlsplit, urlunsplit
from .configuration import settings as mail_settings
from django.utils import timezone
from django.core.validators import validate_email
from django.template.loader import render_to_string
from .models import SENSITIVE_MAIL_KINDS


NO_SENT_COPY_KINDS = ('welcome',)


class DeliveryFailure(Exception):
    def __init__(self, message, *, retry=False, uncertain=False):
        super().__init__(message)
        self.retry, self.uncertain = retry, uncertain


def prepare_sent_copy(row, raw):
    # Welcome messages carry a temporary password. Keep it off the IMAP queue even during SMTP delivery.
    skip = row.kind in NO_SENT_COPY_KINDS
    row.raw_mime = b'' if skip else raw
    row.sent_sync_status = 'skipped' if skip else 'pending'
    row.sent_sync_next_attempt_at = timezone.now()


def send(row):
    settings = mail_settings.snapshot()
    if row.kind in SENSITIVE_MAIL_KINDS and row.cc:
        raise DeliveryFailure('Account emails must have only one recipient.')
    recipients = list(dict.fromkeys([row.recipient, *row.cc]))
    for address in [settings.MAIL_FROM, *recipients]:
        validate_email(address)
    mail = EmailMessage(policy=policy.SMTP)
    for key, value in {
        'From': settings.MAIL_FROM,
        'To': row.recipient,
        'Subject': ' '.join(row.subject.splitlines()),
        'Message-ID': row.rfc_message_id,
        'Date': format_datetime(row.created_at),
        'Auto-Submitted': 'auto-generated',
        'X-Auto-Response-Suppress': 'All',
    }.items():
        mail[key] = value
    if len(recipients) > 1:
        mail['Cc'] = ', '.join(recipients[1:])
    if row.kind in {'ack', 'reply', 'notification'}:
        mail['Reply-To'] = settings.MAIL_FROM
    if row.in_reply_to:
        mail['In-Reply-To'] = row.in_reply_to
        mail['References'] = row.in_reply_to
    action_path, action_label = {
        'verify': ('/accounts/email/verify/', 'Activate My Account'),
        'email_change': ('/accounts/email/verify/', 'Verify New Email'),
        'reset': ('/accounts/reset/', 'Reset Password'),
        'welcome': ('/accounts/login/', 'Sign In'),
        'notification': (f'/tickets/{row.ticket_id}/', 'View Case'),
        'ack': (f'/tickets/{row.ticket_id}/', 'View Case'),
        'reply': (f'/tickets/{row.ticket_id}/', 'View Case'),
        'failure': ('/settings/email/', 'Review Email Delivery'),
    }.get(row.kind, ('', ''))
    action_line = action_url = ''
    if action_path:
        origin = settings.PORTAL_BASE_URL.rstrip('/')
        lines = row.body.splitlines()
        for index in range(len(lines) - 1, -1, -1):
            line = lines[index]
            candidate = line.removeprefix('Sign in: ')
            try:
                url = urlsplit(candidate)
                valid_origin = (
                    url.scheme in {'http', 'https'}
                    and url.hostname
                    and url.username is None
                    and url.password is None
                    and not url.fragment
                )
                url.port  # Reject malformed ports before constructing a replacement URL.
            except ValueError:
                continue
            valid_path = url.path == action_path and not url.query
            if row.kind in {'verify', 'email_change', 'reset'}:
                parts = url.path.removeprefix(action_path).removesuffix('/').split('/')
                valid_path = (
                    url.path.startswith(action_path)
                    and url.path.endswith('/')
                    and len(parts) == (2 if row.kind == 'reset' else 1)
                    and all(part and part not in {'.', '..'} for part in parts)
                )
            if not valid_origin or not valid_path:
                continue
            current_origin = urlunsplit((url.scheme, url.netloc, '', '', '')) == origin
            generated = row.kind in {'verify', 'email_change', 'reset', 'welcome', 'failure'} or (
                index > 0
                and lines[index - 1]
                in {
                    'Use the support portal to view this case and reply:',
                    'View this case in the support portal:',
                }
            )
            if not current_origin and not generated:
                continue
            # Rebase only a generated action; case authors' external links stay untouched.
            action_url = origin + urlunsplit(('', '', url.path, url.query, ''))
            action_line = ('Sign in: ' if line.startswith('Sign in: ') else '') + action_url
            lines[index] = action_line
            row.body = '\n'.join(lines)
            break
    mail.set_content(row.body)
    mail.add_alternative(
        render_to_string(
            'mail_integration/portal_email.html',
            {
                'subject': row.subject,
                'paragraphs': [part.splitlines() for part in row.body.split('\n\n') if part.strip()],
                'action_line': action_line,
                'action_url': action_url,
                'action_label': action_label,
            },
        ),
        subtype='html',
    )
    mail.get_payload()[-1].add_related(
        (settings.BASE_DIR / 'static' / 'logo-aureus.png').read_bytes(),
        maintype='image',
        subtype='png',
        cid='<aureus-logo>',
        disposition='inline',
        filename='aureus-logo.png',
    )
    raw = mail.as_bytes()
    # Save eligible DATA bytes before SMTP so a worker crash cannot lose the Sent copy.
    prepare_sent_copy(row, raw)
    row.sent_sync_error = ''
    row.sent_synced_at = None
    row.save(
        update_fields=['raw_mime', 'sent_sync_status', 'sent_sync_error', 'sent_sync_next_attempt_at', 'sent_synced_at']
    )
    connection, transmitting = None, False
    try:
        context = ssl.create_default_context()
        if settings.MAIL_SMTP_SECURITY == 'ssl':
            connection = smtplib.SMTP_SSL(settings.MAIL_SMTP_HOST, settings.MAIL_SMTP_PORT, timeout=30, context=context)
        elif settings.MAIL_SMTP_SECURITY == 'starttls':
            connection = smtplib.SMTP(settings.MAIL_SMTP_HOST, settings.MAIL_SMTP_PORT, timeout=30)
            connection.starttls(context=context)
        else:
            raise DeliveryFailure('SMTP requires SSL or STARTTLS.')
        if settings.MAIL_SMTP_OAUTH2_TOKEN:
            token = f'user={settings.MAIL_SMTP_USER}\x01auth=Bearer {settings.MAIL_SMTP_OAUTH2_TOKEN}\x01\x01'
            connection.auth('XOAUTH2', lambda challenge=None: token if challenge is None else '')
        elif settings.MAIL_SMTP_USER:
            connection.login(settings.MAIL_SMTP_USER, settings.MAIL_SMTP_PASSWORD)
        transmitting = True
        refused = connection.sendmail(settings.MAIL_FROM, recipients, raw)
        if refused:
            raise DeliveryFailure(
                'Some recipients were rejected after others accepted delivery. Review before retrying.', uncertain=True
            )
    except smtplib.SMTPResponseException as error:
        raise DeliveryFailure(
            f'SMTP rejected the request (code {error.smtp_code}).', retry=400 <= error.smtp_code < 500
        ) from None
    except smtplib.SMTPRecipientsRefused as error:
        retry = all(400 <= result[0] < 500 for result in error.recipients.values())
        raise DeliveryFailure('SMTP rejected the recipient.', retry=retry) from None
    except (OSError, smtplib.SMTPException):
        raise DeliveryFailure(
            'SMTP delivery is unconfirmed.' if transmitting else 'SMTP connection or authentication failed.',
            uncertain=transmitting,
            retry=not transmitting,
        ) from None
    finally:
        if connection:
            # QUIT failures after an accepted DATA must not cause a duplicate send.
            with suppress(Exception):
                connection.quit()
            with suppress(Exception):
                connection.close()
    return raw


def mailbox_settings(support=False):
    settings = mail_settings.snapshot()
    prefix = 'MAIL_SUPPORT_IMAP_' if support else 'MAIL_IMAP_'
    return {
        key.lower(): getattr(settings, prefix + key)
        for key in ('HOST', 'PORT', 'SECURITY', 'USER', 'PASSWORD', 'OAUTH2_TOKEN', 'FOLDER')
    }


def open_inbox(mailbox=None):
    """Connect to a configured mailbox using certificate-verified IMAP TLS."""
    mailbox = mailbox or mailbox_settings()
    context = ssl.create_default_context()
    if mailbox['security'] == 'ssl':
        connection = imaplib.IMAP4_SSL(
            mailbox['host'],
            mailbox['port'],
            ssl_context=context,
            timeout=30,
        )
    elif mailbox['security'] == 'starttls':
        connection = imaplib.IMAP4(mailbox['host'], mailbox['port'], timeout=30)
        try:
            connection.starttls(ssl_context=context)
        except Exception:
            with suppress(Exception):
                connection.shutdown()
            raise
    else:
        raise ValueError('IMAP requires SSL or STARTTLS.')
    try:
        if mailbox['oauth2_token']:
            token = (f'user={mailbox["user"]}\x01auth=Bearer {mailbox["oauth2_token"]}\x01\x01').encode()
            connection.authenticate('XOAUTH2', lambda challenge: token)
        else:
            connection.login(mailbox['user'], mailbox['password'])
        return connection
    except Exception:
        with suppress(Exception):
            connection.shutdown()
        raise
