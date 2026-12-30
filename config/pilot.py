"""Trusted local-network HTTP pilot; use config.production behind HTTPS publicly."""

from .settings import *
from .production_paths import native_pilot, storage_layout

if native_pilot():
    try:
        _storage = storage_layout(BASE_DIR)
    except ValueError as error:
        raise ImproperlyConfigured(str(error)) from error
    PRIVATE_ATTACHMENT_ROOT = _storage.files
    MAIL_CONFIGURATION_FILE = _storage.mail_settings
    PORTAL_LOGO_FILE = _storage.state / 'Configuration' / 'portal-logo.png'

DEBUG = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
ALLOW_LOCAL_HTTP_MAIL = True
WSGI_APPLICATION = 'config.pilot_wsgi.application'
