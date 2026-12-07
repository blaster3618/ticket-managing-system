"""Isolated tests: no live database, mail server, or maintenance locks."""
import os

os.environ.setdefault('DJANGO_SECRET_KEY', 'isolated-tests-only')
from .settings import *

DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
MIDDLEWARE = [item for item in MIDDLEWARE if item != 'config.maintenance.MaintenanceMiddleware']
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
PORTAL_MAIL_ENABLED = False
PORTAL_MAIL_PAUSED = False
MAIL_CONFIGURATION_FILE = None
