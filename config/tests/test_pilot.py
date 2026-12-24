"""Pilot configuration remains usable over HTTP without debug error pages."""

import os
import subprocess
import sys
import unittest


class PilotTests(unittest.TestCase):
    def test_pilot_has_debug_off_http_cookies_and_static_handler(self):
        command = '''
from django.conf import settings
from django.contrib.staticfiles.handlers import StaticFilesHandler
from config.pilot_wsgi import application
assert not settings.DEBUG
assert not settings.SESSION_COOKIE_SECURE
assert not settings.CSRF_COOKIE_SECURE
assert not settings.SECURE_SSL_REDIRECT
assert settings.ALLOW_LOCAL_HTTP_MAIL
assert isinstance(application, StaticFilesHandler)
assert application._should_handle('/static/css/site.css')
assert not application._should_handle('/private-attachments/secret.txt')
'''
        env = {
            **os.environ,
            'DJANGO_SETTINGS_MODULE': 'config.pilot',
            'DJANGO_DEBUG': '1',
            'DJANGO_SECRET_KEY': 'isolated-pilot-test-key',
        }
        result = subprocess.run([sys.executable, '-c', command], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
