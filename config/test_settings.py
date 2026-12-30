"""Isolated tests: no live database, mail server, or maintenance locks."""

import os

os.environ.setdefault('DJANGO_SECRET_KEY', 'isolated-tests-only')
from .settings import *

if os.environ.get('PORTAL_TEST_POSTGRES') == '1':
    # Require an explicit development connection instead of the installation defaults.
    if not all(os.environ.get(key) for key in ('PGDATABASE', 'PGUSER', 'PGPASSWORD', 'PGHOST', 'PGPORT')):
        raise ImproperlyConfigured('Set all five PostgreSQL connection variables for the isolated test server.')
else:
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
MIDDLEWARE = [item for item in MIDDLEWARE if item != 'config.maintenance.MaintenanceMiddleware']
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
PORTAL_MAIL_ENABLED = False
PORTAL_MAIL_PAUSED = False
MAIL_CONFIGURATION_FILE = None
PORTAL_LOGO_FILE = None
PORTAL_UPDATE_REPOSITORY = ''
PORTAL_UPDATE_PUBLIC_KEY = ''
