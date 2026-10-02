"""Standard SMTP/IMAP transports with verified TLS and no credential logging."""
import imaplib
import smtplib
import ssl
from contextlib import suppress
from email.message import EmailMessage
from email.utils import format_datetime
from django.conf import settings


class DeliveryFailure(Exception):
    def __init__(self, message, *, retry=False, uncertain=False):
        super().__init__(message)
        self.retry, self.uncertain = retry, uncertain


def send(row):
    mail = EmailMessage()
    for key, value in {'From':settings.MAIL_FROM, 'To':row.recipient,
                       'Subject':' '.join(row.subject.splitlines()),
                       'Message-ID':row.rfc_message_id,
                       'Date':format_datetime(row.created_at),
                       'Auto-Submitted':'auto-generated',
                       'X-Auto-Response-Suppress':'All'}.items():
        mail[key] = value
    if row.kind in {'ack', 'reply'}:
        mail['Reply-To'] = settings.MAIL_FROM
    if row.in_reply_to:
        mail['In-Reply-To'] = row.in_reply_to
        mail['References'] = row.in_reply_to
    mail.set_content(row.body)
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
        connection.send_message(mail)
    except smtplib.SMTPResponseException as error:
        raise DeliveryFailure(f'SMTP rejected the request (code {error.smtp_code}).', retry=400 <= error.smtp_code < 500) from None
    except smtplib.SMTPRecipientsRefused as error:
        retry = all(400 <= result[0] < 500 for result in error.recipients.values())
        raise DeliveryFailure('SMTP rejected the recipient.', retry=retry) from None
    except (OSError, smtplib.SMTPException):
        raise DeliveryFailure('SMTP delivery is unconfirmed.' if transmitting else 'SMTP connection or authentication failed.',
                              uncertain=transmitting, retry=not transmitting) from None
    finally:
        if connection:
            # QUIT failures after an accepted DATA must not cause a duplicate send.
            with suppress(OSError, smtplib.SMTPException): connection.quit()
            with suppress(OSError): connection.close()


def open_inbox():
    context = ssl.create_default_context()
    if settings.MAIL_IMAP_SECURITY == 'ssl':
        connection = imaplib.IMAP4_SSL(settings.MAIL_IMAP_HOST, settings.MAIL_IMAP_PORT, ssl_context=context, timeout=30)
    elif settings.MAIL_IMAP_SECURITY == 'starttls':
        connection = imaplib.IMAP4(settings.MAIL_IMAP_HOST, settings.MAIL_IMAP_PORT, timeout=30)
        try: connection.starttls(ssl_context=context)
        except Exception:
            connection.shutdown()
            raise
    else:
        raise ValueError('IMAP requires SSL or STARTTLS.')
    try:
        if settings.MAIL_IMAP_OAUTH2_TOKEN:
            token = f'user={settings.MAIL_IMAP_USER}\x01auth=Bearer {settings.MAIL_IMAP_OAUTH2_TOKEN}\x01\x01'.encode()
            connection.authenticate('XOAUTH2', lambda challenge: token)
        else:
            connection.login(settings.MAIL_IMAP_USER, settings.MAIL_IMAP_PASSWORD)
        return connection
    except Exception:
        connection.shutdown()
        raise
