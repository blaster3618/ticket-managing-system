import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
PORTAL_UPDATE_REPOSITORY = os.environ.get('PORTAL_UPDATE_REPOSITORY', '').strip()
PORTAL_UPDATE_PUBLIC_KEY = os.environ.get('PORTAL_UPDATE_PUBLIC_KEY', '').strip()
PORTAL_UPDATE_AUTOMATIC = os.environ.get('PORTAL_UPDATE_AUTOMATIC', '1') == '1'
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY in the environment.")
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts",
    "tickets",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.middleware.ActivityMiddleware",
    "accounts.middleware.IdleSessionMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "accounts.middleware.InitialPasswordChangeMiddleware",
    "accounts.middleware.UserTimeZoneMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
MIDDLEWARE.insert(0, "config.maintenance.MaintenanceMiddleware")
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "accounts.context_processors.portal_role",
            ]
        },
    }
]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("PGDATABASE", "support_portal"),
        "USER": os.environ.get("PGUSER", "support_portal"),
        "PASSWORD": os.environ.get("PGPASSWORD", ""),
        "HOST": os.environ.get("PGHOST", "127.0.0.1"),
        "PORT": os.environ.get("PGPORT", "5432"),
    }
}
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}}
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"
LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "Asia/Kuala_Lumpur")
USE_TZ = True
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 10 * 60 * 60
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
WSGI_APPLICATION = "config.wsgi.application"

# Never mount this directory under MEDIA_URL or the web server's static routes.
PRIVATE_ATTACHMENT_ROOT = Path(os.environ.get("PRIVATE_ATTACHMENT_ROOT", BASE_DIR / "private-attachments"))
PORTAL_LOGO_FILE = BASE_DIR / ".local" / "portal-logo.png"
DATA_UPLOAD_MAX_NUMBER_FILES = 20  # Absolute parser ceiling; policy limits are enforced per case.

# One database-backed limiter covers portal and administrator sign-in.
from datetime import timedelta

INSTALLED_APPS += ["axes"]
MIDDLEWARE += ["axes.middleware.AxesMiddleware"]
AUTHENTICATION_BACKENDS = ["axes.backends.AxesStandaloneBackend", "django.contrib.auth.backends.ModelBackend"]
AXES_FAILURE_LIMIT = 10
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = ["username", "ip_address"]
AXES_RESET_ON_SUCCESS = True
AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False
AXES_LOCKOUT_TEMPLATE = "registration/locked_out.html"
AXES_CLIENT_IP_CALLABLE = "accounts.views.login_client_ip"

INSTALLED_APPS += ["mail_integration"]
PORTAL_MAIL_ENABLED = os.environ.get("PORTAL_MAIL_ENABLED", "0") == "1"
PORTAL_MAIL_PAUSED = os.environ.get("PORTAL_MAIL_PAUSED", "0") == "1"
PORTAL_BASE_URL = os.environ.get("PORTAL_BASE_URL", "http://127.0.0.1:8080").rstrip("/")
MAIL_FROM = os.environ.get("MAIL_FROM", "support@localhost")
MAIL_SMTP_HOST = os.environ.get("MAIL_SMTP_HOST", "")
MAIL_SMTP_PORT = int(os.environ.get("MAIL_SMTP_PORT", "465"))
MAIL_SMTP_SECURITY = os.environ.get("MAIL_SMTP_SECURITY", "ssl")
MAIL_SMTP_USER = os.environ.get("MAIL_SMTP_USER", "")
MAIL_SMTP_PASSWORD = os.environ.get("MAIL_SMTP_PASSWORD", "")
MAIL_SMTP_OAUTH2_TOKEN = os.environ.get("MAIL_SMTP_OAUTH2_TOKEN", "")
# Incoming mailbox uses encrypted IMAP (port 993 by default).
MAIL_IMAP_HOST = os.environ.get("MAIL_IMAP_HOST", "")
MAIL_IMAP_PORT = int(os.environ.get("MAIL_IMAP_PORT", "993"))
MAIL_IMAP_SECURITY = os.environ.get("MAIL_IMAP_SECURITY", "ssl")
MAIL_IMAP_USER = os.environ.get("MAIL_IMAP_USER", "")
MAIL_IMAP_PASSWORD = os.environ.get("MAIL_IMAP_PASSWORD", "")
MAIL_IMAP_OAUTH2_TOKEN = os.environ.get("MAIL_IMAP_OAUTH2_TOKEN", "")
MAIL_IMAP_FOLDER = os.environ.get("MAIL_IMAP_FOLDER", "INBOX")
MAIL_SENT_FOLDER = os.environ.get("MAIL_SENT_FOLDER", "Sent")
MAIL_SUPPORT_ADDRESS = os.environ.get("MAIL_SUPPORT_ADDRESS", "")
# Optional second inbox; the primary IMAP credentials belong to the no-reply sender.
MAIL_SUPPORT_IMAP_HOST = os.environ.get("MAIL_SUPPORT_IMAP_HOST", "")
MAIL_SUPPORT_IMAP_PORT = int(os.environ.get("MAIL_SUPPORT_IMAP_PORT", "993"))
MAIL_SUPPORT_IMAP_SECURITY = os.environ.get("MAIL_SUPPORT_IMAP_SECURITY", "ssl")
MAIL_SUPPORT_IMAP_USER = os.environ.get("MAIL_SUPPORT_IMAP_USER", "")
MAIL_SUPPORT_IMAP_PASSWORD = os.environ.get("MAIL_SUPPORT_IMAP_PASSWORD", "")
MAIL_SUPPORT_IMAP_OAUTH2_TOKEN = os.environ.get("MAIL_SUPPORT_IMAP_OAUTH2_TOKEN", "")
MAIL_SUPPORT_IMAP_FOLDER = os.environ.get("MAIL_SUPPORT_IMAP_FOLDER", "INBOX")
MAIL_TRUSTED_AUTHSERV = os.environ.get("MAIL_TRUSTED_AUTHSERV", "")
MAIL_MAX_BYTES = 10_000_000
PASSWORD_RESET_TIMEOUT = 3600
