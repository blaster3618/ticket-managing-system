"""Trusted local-network HTTP pilot; use config.production behind HTTPS publicly."""

from .settings import *

DEBUG = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
ALLOW_LOCAL_HTTP_MAIL = True
WSGI_APPLICATION = 'config.pilot_wsgi.application'
