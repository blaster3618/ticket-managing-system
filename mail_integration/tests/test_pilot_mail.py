from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, override_settings

from ..services import portal_url


@override_settings(DEBUG=False)
class PilotMailURLTests(SimpleTestCase):
    @override_settings(ALLOW_LOCAL_HTTP_MAIL=True, PORTAL_BASE_URL='http://127.0.0.1:8080')
    def test_pilot_preserves_local_mail_links_without_debug_pages(self):
        self.assertEqual(portal_url('/tickets/1/'), 'http://127.0.0.1:8080/tickets/1/')

    @override_settings(ALLOW_LOCAL_HTTP_MAIL=False, PORTAL_BASE_URL='http://127.0.0.1:8080')
    def test_non_pilot_configuration_rejects_http(self):
        with self.assertRaises(ValidationError):
            portal_url('/tickets/1/')

    @override_settings(ALLOW_LOCAL_HTTP_MAIL=True)
    def test_pilot_exception_never_allows_remote_http_or_embedded_credentials(self):
        for origin in [
            'http://192.168.1.2:8080',
            'http://example.com',
            'http://127.0.0.1.example.com',
            'http://user:password@localhost:8080',
        ]:
            with self.subTest(origin=origin), self.settings(PORTAL_BASE_URL=origin):
                with self.assertRaises(ValidationError):
                    portal_url('/tickets/1/')

    @override_settings(ALLOW_LOCAL_HTTP_MAIL=True, PORTAL_BASE_URL='https://support.example.com')
    def test_https_links_are_unchanged(self):
        self.assertEqual(portal_url('/tickets/1/'), 'https://support.example.com/tickets/1/')
