"""HTTPS deployment settings. Serve through a trusted loopback reverse proxy."""

from .settings import *
from .production_paths import storage_paths

if 'PORTAL_STATE_DIR' in os.environ:
    try:
        PORTAL_STATE_DIR, PRIVATE_ATTACHMENT_ROOT = storage_paths(BASE_DIR)
    except ValueError as error:
        raise ImproperlyConfigured(str(error)) from error
    MAIL_CONFIGURATION_FILE = PORTAL_STATE_DIR / 'mail-settings.json'
    PORTAL_LOGO_FILE = PORTAL_STATE_DIR / 'portal-logo.png'
    STATIC_ROOT = PORTAL_STATE_DIR / 'staticfiles'

DEBUG = False
ALLOWED_HOSTS = [host.strip() for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",") if host.strip()]
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("Set explicit DJANGO_ALLOWED_HOSTS for the pilot/deployment.")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5:
    raise ImproperlyConfigured("Use a strong, random DJANGO_SECRET_KEY of at least 50 characters.")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 3600
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_REFERRER_POLICY = "same-origin"
# Only enable when the backend is private and the proxy replaces this header.
if os.environ.get("DJANGO_TRUST_PROXY_SSL") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
