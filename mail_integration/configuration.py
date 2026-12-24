"""Private, atomic mail settings shared by the web app and its workers."""

import json
import os
from pathlib import Path
import tempfile

from django.conf import settings as django_settings
from config.runtime_guard import single_instance


MAIL_KEYS = (
    'PORTAL_MAIL_ENABLED',
    'PORTAL_BASE_URL',
    'MAIL_FROM',
    'MAIL_SUPPORT_ADDRESS',
    'MAIL_SENT_FOLDER',
    *(
        prefix + name
        for prefix in ('MAIL_SMTP_', 'MAIL_IMAP_', 'MAIL_SUPPORT_IMAP_')
        for name in ('HOST', 'PORT', 'SECURITY', 'USER', 'PASSWORD', 'OAUTH2_TOKEN')
    ),
    'MAIL_IMAP_FOLDER',
    'MAIL_SUPPORT_IMAP_FOLDER',
    'MAIL_TRUSTED_AUTHSERV',
)
READ_ERROR = (
    'Stored email settings could not be read. Email is paused; an administrator can save corrected settings below.'
)


def configuration_path():
    value = getattr(
        django_settings, 'MAIL_CONFIGURATION_FILE', django_settings.BASE_DIR / '.local' / 'mail-settings.json'
    )
    return Path(value) if value is not None else None


def read_configuration():
    try:
        path = configuration_path()
        if path is None:
            return {}, ''
        if path.stat().st_size > 65536:
            raise ValueError
        values = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(values, dict) or values.keys() - set(MAIL_KEYS):
            raise ValueError
        for key, value in values.items():
            expected = bool if key == 'PORTAL_MAIL_ENABLED' else int if key.endswith('_PORT') else str
            if type(value) is not expected:
                raise ValueError
        return values, ''
    except FileNotFoundError:
        return {}, ''
    except (OSError, ValueError, UnicodeError):
        return {}, READ_ERROR


class MailSettings:
    def __init__(self, values=None, error=''):
        self.values, self.error = values, error

    def snapshot(self):
        return MailSettings(*read_configuration()) if self.values is None else self

    def __getattr__(self, key):
        if key not in MAIL_KEYS:
            return getattr(django_settings, key)
        current = self.snapshot()
        if key == 'PORTAL_MAIL_ENABLED' and (current.error or getattr(django_settings, 'PORTAL_MAIL_PAUSED', False)):
            return False
        return current.values.get(key, getattr(django_settings, key))


settings = MailSettings()


def save_configuration(values):
    if values.keys() - set(MAIL_KEYS):
        raise ValueError('Unknown email setting.')
    path = configuration_path()
    if path is None:
        raise OSError('Mail configuration storage is disabled.')
    path.parent.mkdir(parents=True, exist_ok=True)
    with single_instance('mail-settings:' + str(path.resolve())):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8', dir=path.parent, prefix='.mail-settings-', delete=False
            ) as output:
                temporary = Path(output.name)
                json.dump(values, output, indent=2)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()
