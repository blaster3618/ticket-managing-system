"""Serve static assets alongside the application for the trusted LAN pilot."""

import os
from django.core.wsgi import get_wsgi_application
from django.contrib.staticfiles.handlers import StaticFilesHandler

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.pilot')
# shortcut: Django's static handler is for the LAN pilot; use a web server with HTTPS publicly.
application = StaticFilesHandler(get_wsgi_application())
