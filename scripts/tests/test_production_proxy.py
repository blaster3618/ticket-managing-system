"""Exercise the IIS template and the real Waitress/Django proxy handoff without a server."""

from io import BytesIO
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / 'deploy/windows/web.config.example'


def check_proxy():
    from django.core.handlers.wsgi import WSGIRequest
    from django.http import HttpResponse
    from django.middleware.security import SecurityMiddleware
    from waitress.adjustments import Adjustments
    from waitress.proxy_headers import proxy_headers_middleware
    from scripts.local_runtime import web_command

    options, target = Adjustments.parse_args(web_command(port=8080, production=True)[4:])
    assert target == ['config.wsgi:application']
    del options['help'], options['call']
    config = Adjustments(**options)
    headers = {item.get('name'): item.get('value') for item in ET.parse(TEMPLATE).findall('.//serverVariables/set')}

    def backend(env, start_response):
        request = WSGIRequest(env)
        response = SecurityMiddleware(lambda r: HttpResponse('OK'))(request)
        return response.status_code, request.build_absolute_uri(), env['REMOTE_ADDR']

    proxy = proxy_headers_middleware(
        backend,
        trusted_proxy=config.trusted_proxy,
        trusted_proxy_count=config.trusted_proxy_count,
        trusted_proxy_headers=config.trusted_proxy_headers,
        clear_untrusted=config.clear_untrusted_proxy_headers,
    )

    def request(peer, host, client):
        env = {
            'REMOTE_ADDR': peer,
            'HTTP_HOST': host,
            'SERVER_NAME': '127.0.0.1',
            'SERVER_PORT': '8080',
            'wsgi.url_scheme': 'http',
            'wsgi.input': BytesIO(),
            'REQUEST_METHOD': 'GET',
            'PATH_INFO': '/login/',
        }
        env.update({key: value.replace('{REMOTE_ADDR}', client) for key, value in headers.items()})
        return proxy(env, None)

    # ARR can append the actual client to the header already overwritten by URL Rewrite.
    for client in ('192.0.2.8', '192.0.2.8, 192.0.2.8', '2001:db8::1'):
        assert request('127.0.0.1', '127.0.0.1:8080', client) == (
            200,
            'https://support.example.com/login/',
            client.split(',')[-1].strip(),
        )
    assert request('192.0.2.9', 'support.example.com', '192.0.2.8') == (
        301,
        'http://support.example.com/login/',
        '192.0.2.9',
    )


class ProductionProxyTests(unittest.TestCase):
    def test_iis_only_proxies_https_portal_requests_and_preserves_errors(self):
        site = ET.parse(TEMPLATE).find('system.webServer')
        self.assertEqual(site.find('httpErrors').get('existingResponse'), 'PassThrough')
        guard, static, proxy = site.findall('rewrite/rules/rule')
        self.assertEqual(guard.get('patternSyntax'), 'Wildcard')
        self.assertEqual(guard.find('match').get('url'), '*')
        conditions = guard.find('conditions')
        self.assertEqual(conditions.get('logicalGrouping'), 'MatchAll')
        self.assertEqual(
            [condition.attrib for condition in conditions],
            [
                {'input': '{HTTPS}/{HTTP_HOST}', 'pattern': 'on/support.example.com' + port, 'negate': 'true'}
                for port in ('', ':443')
            ],
        )
        self.assertEqual(guard.find('action').get('type'), 'CustomResponse')
        self.assertEqual(guard.find('action').get('statusCode'), '403')
        static_pattern = static.find('match').get('url')
        self.assertTrue(re.match(static_pattern, 'static/admin/css/base.css'))
        self.assertFalse(re.match(static_pattern, 'private-attachments/document.pdf'))
        self.assertEqual(static.find('action').get('type'), 'None')
        self.assertEqual(static.get('stopProcessing'), 'true')
        self.assertEqual(proxy.find('action').get('url'), 'http://127.0.0.1:8080/{R:1}')
        self.assertEqual(proxy.find('action').get('appendQueryString'), 'true')
        for item in proxy.findall('serverVariables/set'):
            self.assertEqual(item.get('replace'), 'true')

    def test_forwarded_headers_reach_django_only_from_trusted_peer(self):
        env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'TEMP', 'TMP') if key in os.environ}
        env.update(
            DJANGO_SETTINGS_MODULE='config.production',
            DJANGO_SECRET_KEY=secrets.token_urlsafe(60),
            DJANGO_ALLOWED_HOSTS='support.example.com',
            DJANGO_TRUST_PROXY_SSL='1',
            PORTAL_BASE_URL='https://support.example.com',
        )
        command = 'from scripts.tests.test_production_proxy import check_proxy; check_proxy()'
        result = subprocess.run(
            [sys.executable, '-B', '-c', command], cwd=ROOT, env=env, capture_output=True, text=True, timeout=20
        )
        self.assertEqual(result.returncode, 0, result.stderr)
