from django.apps import AppConfig
from .configuration import settings as mail_settings
from django.core.checks import Error, Warning, register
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

    # Retain the deduplication tombstone so old mail cannot recreate a deleted case.
    InboundMail.objects.filter(ticket_id=instance.pk).update(
        raw=b'', body='', sender='', subject='', reason='Associated case permanently deleted.'
    )


def mail_configuration(app_configs=None, *, values=None, **kwargs):
    settings = values or mail_settings.snapshot()
    if settings.error:
        return [Warning(settings.error, id='mail.W001')]
    # Validate the requested enable setting even while the host emergency pause is active.
    if values is not None and 'PORTAL_MAIL_ENABLED' in values.values:
        enabled = values.values['PORTAL_MAIL_ENABLED']
    else:
        enabled = settings.PORTAL_MAIL_ENABLED
    if not enabled:
        return []
    from .services import portal_url

    errors = []
    try:
        portal_url('/', mail_settings=settings)
        validate_email(settings.MAIL_FROM)
    except (ValidationError, ValueError):
        errors.append(
            Error('Configure MAIL_FROM and a valid PORTAL_BASE_URL (HTTPS outside local debug).', id='mail.E001')
        )

    def valid_port(value):
        return isinstance(value, int) and 1 <= value <= 65535

    if (
        not settings.MAIL_SMTP_HOST
        or settings.MAIL_SMTP_SECURITY not in {'ssl', 'starttls'}
        or not valid_port(settings.MAIL_SMTP_PORT)
        or bool(settings.MAIL_SMTP_OAUTH2_TOKEN)
        and not settings.MAIL_SMTP_USER
        or bool(settings.MAIL_SMTP_USER)
        and not (settings.MAIL_SMTP_PASSWORD or settings.MAIL_SMTP_OAUTH2_TOKEN)
    ):
        errors.append(Error('Configure an SMTP host using SSL or STARTTLS.', id='mail.E002'))
    if not str(settings.MAIL_SENT_FOLDER).strip():
        errors.append(Error('Configure the Roundcube Sent folder name.', id='mail.E004'))

    def imap_invalid(prefix):
        return bool(getattr(settings, prefix + 'HOST')) and (
            not getattr(settings, prefix + 'USER')
            or not (getattr(settings, prefix + 'PASSWORD') or getattr(settings, prefix + 'OAUTH2_TOKEN'))
            or not valid_port(getattr(settings, prefix + 'PORT'))
            or getattr(settings, prefix + 'SECURITY') not in {'ssl', 'starttls'}
            or not getattr(settings, prefix + 'FOLDER').strip()
        )

    if imap_invalid('MAIL_IMAP_'):
        errors.append(
            Error(
                'Configure the IMAP username, authentication, folder and TLS port (normally 993 with SSL).',
                id='mail.E003',
            )
        )
    if imap_invalid('MAIL_SUPPORT_IMAP_'):
        errors.append(
            Error('Configure the optional support IMAP username, authentication, folder and TLS port.', id='mail.E005')
        )
    # Keep the administrator's repair page reachable when host settings are incomplete.
    if values is None:
        return [Warning(error.msg, id=error.id.replace('.E', '.W')) for error in errors]
    return errors
