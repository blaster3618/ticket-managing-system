from django.apps import AppConfig
from django.conf import settings
from django.core.checks import Error, register
from django.core.exceptions import ValidationError
from django.core.validators import validate_email


class MailIntegrationConfig(AppConfig):
    name = 'mail_integration'

    def ready(self):
        register()(mail_configuration)
        from django.db.models.signals import pre_delete
        pre_delete.connect(purge_case_mail, sender='tickets.Ticket', dispatch_uid='purge-case-mail')


def purge_case_mail(sender, instance, **kwargs):
    from .models import InboundMail
    # Retain only the deduplication tombstone so old IMAP mail cannot recreate a deleted case.
    InboundMail.objects.filter(ticket_id=instance.pk).update(raw=b'', body='', sender='', subject='',
        reason='Associated case permanently deleted.')


def mail_configuration(app_configs=None, **kwargs):
    if not settings.PORTAL_MAIL_ENABLED: return []
    from .services import portal_url
    errors = []
    try:
        portal_url('/')
        validate_email(settings.MAIL_FROM)
    except (ValidationError, ValueError):
        errors.append(Error('Configure MAIL_FROM and a valid PORTAL_BASE_URL (HTTPS outside local debug).', id='mail.E001'))
    if not settings.MAIL_SMTP_HOST or settings.MAIL_SMTP_SECURITY not in {'ssl','starttls'}:
        errors.append(Error('Configure an SMTP host using SSL or STARTTLS.', id='mail.E002'))
    if settings.MAIL_IMAP_HOST and (settings.MAIL_IMAP_SECURITY not in {'ssl','starttls'} or not settings.MAIL_IMAP_USER):
        errors.append(Error('Configure the IMAP username and SSL or STARTTLS.', id='mail.E003'))
    return errors
