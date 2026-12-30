"""Offline release tests. Keys and all sample bytes exist only for the test run."""

import base64
import hashlib
import json
from email.message import Message
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, build_opener

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from accounts import release_client as client

REPOSITORY = 'example/ticket-portal'
API = 'https://api.github.com/repos/' + REPOSITORY
DOWNLOAD = f'https://github.com/{REPOSITORY}/releases/download/v1.2.3/'
NAME = 'TicketSupportSetup-1.2.3-x64.exe'
SAMPLE = b'synthetic test bytes' * 5000


def response(body):
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    stream = BytesIO(body)
    stream.status = 200
    return stream


def http_error(code, location=''):
    return HTTPError(API, code, 'test', {'Location': location}, BytesIO())


class ReleaseClientTests(TestCase):
    def setUp(self):
        opener = patch.object(client, 'build_opener')
        self.open = opener.start().return_value.open
        self.addCleanup(opener.stop)
        self.key = Ed25519PrivateKey.generate()
        self.public = base64.b64encode(self.key.public_key().public_bytes_raw()).decode()
        self.manifest = {
            'repository': REPOSITORY,
            'version': '1.2.3',
            'file': NAME,
            'size': len(SAMPLE),
            'sha256': hashlib.sha256(SAMPLE).hexdigest(),
        }
        self.release = {
            'tag_name': 'v1.2.3',
            'draft': False,
            'prerelease': False,
            'body': 'Example update',
            'html_url': 'https://elsewhere.invalid/',
            'assets': [
                {'name': name, 'state': 'uploaded', 'size': size, 'browser_download_url': 'https://elsewhere.invalid/'}
                for name, size in (
                    (NAME, len(SAMPLE)),
                    ('release-manifest.json', len(json.dumps(self.manifest))),
                    ('release-manifest.sig', 89),
                )
            ],
        }

    def signed(self, manifest=None):
        body = json.dumps(self.manifest if manifest is None else manifest).encode()
        signature = base64.b64encode(self.key.sign(body)) + b'\n'
        self.release['assets'][1]['size'] = len(body)
        return [response(self.release), response(body), response(signature)]

    def approved(self):
        self.open.side_effect = self.signed()
        return client.latest(REPOSITORY, self.public)

    def test_versions_and_repository(self):
        self.assertLess(client.version_key('0.3.3-preview'), client.version_key('0.3.3'))
        self.assertLess(client.version_key('0.3.9'), client.version_key('0.3.10-preview'))
        for version in ('1.02.3', 'v1.2.3', '1.2.3-rc', '1.2', '1.2.3/..', '1.2.٣', None):
            with self.assertRaises(client.InvalidRelease):
                client.version_key(version)
        self.assertTrue(client.valid_repository('Team-1/portal_2.0'))
        for value in ('Org/..', 'Org/.', 'Org/dir/path', 'Org/repo#', 'Org//', 'a@github.com/a', 'a/b%2F', None):
            self.assertFalse(client.valid_repository(value))
            with self.assertRaises(client.InvalidRelease):
                client.latest(value, '')
        self.open.assert_not_called()

    def test_unconfigured_key_only_permits_notifications(self):
        self.open.side_effect = [response(self.release)]
        info = client.latest(REPOSITORY, '')
        self.assertEqual(
            info,
            {
                'version': '1.2.3',
                'url': f'https://github.com/{REPOSITORY}/releases/tag/v1.2.3',
                'notes': 'Example update',
                'verified': False,
            },
        )
        with self.assertRaises(client.InvalidRelease):
            client.download(REPOSITORY, '', {**info, 'verified': True})
        with self.assertRaises(client.InvalidRelease):
            client.download(REPOSITORY, self.public, info)
        self.assertEqual(self.open.call_count, 1)
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, API + '/releases/latest')
        self.assertIsNone(request.data)
        self.assertEqual(set(request.headers), {'User-agent', 'Accept'})
        self.assertLessEqual(self.open.call_args.kwargs['timeout'], 10)

    def test_confirm_public_repo_before_reporting_no_release(self):
        self.open.side_effect = [http_error(404), response({'private': False, 'full_name': REPOSITORY})]
        self.assertIsNone(client.latest(REPOSITORY, self.public))
        self.assertEqual(self.open.call_args.args[0].full_url, API)
        self.open.side_effect = [http_error(404), http_error(404)]
        with self.assertRaises(client.ReleaseError):
            client.latest(REPOSITORY, '')

    def test_release_notes_are_bounded_and_safe_to_store_as_text(self):
        self.open.side_effect = [response({**self.release, 'body': '\x00\udfff' + 'a' * 8000})]
        notes = client.latest(REPOSITORY, '')['notes']
        self.assertEqual(len(notes), 8000)
        self.assertNotIn('\x00', notes)
        self.assertTrue(notes.encode('utf-8'))

    def test_reject_unstable_tags_drafts_and_malformed_data(self):
        for change in (
            {'draft': True},
            {'prerelease': True},
            {'tag_name': 'v1.2.3-preview'},
            {'tag_name': '1.2.3'},
            {'tag_name': 'v1.2.3/extra'},
        ):
            self.open.side_effect = [response({**self.release, **change})]
            with self.assertRaises(client.InvalidRelease):
                client.latest(REPOSITORY, '')
        for body in (b'[]', b'{', b'{"tag_name":"v1.2.3","tag_name":"v1.2.4"}', b'x' * (1024 * 1024 + 1)):
            self.open.side_effect = [response(body)]
            with self.assertRaises(client.InvalidRelease):
                client.latest(REPOSITORY, '')

    def test_unsafe_redirects_and_service_errors(self):
        self.open.side_effect = [http_error(302, 'https://release-assets.githubusercontent.com/path')]
        with self.assertRaises(client.ReleaseError):
            client.latest(REPOSITORY, '')
        for location in (
            'http://release-assets.githubusercontent.com/a',
            'https://release-assets.githubusercontent.com.evil.invalid/a',
            'https://user@objects.githubusercontent.com/a',
            'file:///fake',
            '//example.invalid',
        ):
            self.open.side_effect = [response(self.release), http_error(302, location)]
            with self.assertRaises(client.InvalidRelease):
                client.latest(REPOSITORY, self.public)
        for error in (TimeoutError('private query'), http_error(403), http_error(500)):
            self.open.side_effect = [error]
            with self.assertRaises(client.ReleaseError) as caught:
                client.latest(REPOSITORY, '')
            self.assertNotIn('private query', str(caught.exception))

    def test_opener_does_not_inherit_proxies_or_follow_a_redirect_automatically(self):
        redirect = response(b'')
        redirect.code, redirect.status, redirect.msg = 302, 302, 'Found'
        redirect.headers = Message()
        redirect.headers['Location'] = 'https://example.invalid/redirect'
        redirect.info = lambda: redirect.headers
        with (
            patch.object(client, 'build_opener', build_opener),
            patch('urllib.request.getproxies', side_effect=AssertionError('Unexpected proxy lookup')),
            patch.object(HTTPSHandler, 'https_open', return_value=redirect) as transport,
        ):
            with self.assertRaises(client.ReleaseError):
                client.latest(REPOSITORY, '')
            self.assertEqual(transport.call_count, 1)
            self.assertTrue(redirect.closed)

    def test_request_deadline_applies_to_a_slow_response(self):
        self.open.side_effect = [response(self.release)]
        with patch.object(client.time, 'monotonic', side_effect=[0, 1, 21]):
            with self.assertRaises(client.ReleaseError):
                client.latest(REPOSITORY, '')

    def test_verified_download_uses_derived_urls_and_one_trusted_redirect(self):
        info = self.approved()
        self.assertTrue(info['verified'])
        self.assertEqual(info['sha256'], self.manifest['sha256'])
        self.assertEqual(info['filename'], NAME)
        trusted = 'https://release-assets.githubusercontent.com/github-production-release-asset/example'
        self.open.side_effect = [*self.signed(), http_error(302, trusted), response(SAMPLE)]
        with client.download(REPOSITORY, self.public, info) as file:
            self.assertEqual(file.tell(), 0)
            self.assertEqual(file.read(), SAMPLE)
        self.assertEqual(
            [call.args[0].full_url for call in self.open.call_args_list],
            [
                API + '/releases/latest',
                DOWNLOAD + 'release-manifest.json',
                DOWNLOAD + 'release-manifest.sig',
            ]
            * 2
            + [DOWNLOAD + NAME, trusted],
        )
        self.open.side_effect = [*self.signed(), http_error(302, trusted), http_error(302, trusted)]
        with self.assertRaises(client.ReleaseError):
            client.download(REPOSITORY, self.public, info)

    def test_invalid_signature_wrong_key_and_modified_bytes(self):
        for key in ('invalid', base64.b64encode(bytes(32)).decode()):
            self.open.side_effect = self.signed()
            with self.assertRaises(client.InvalidRelease):
                client.latest(REPOSITORY, key)
        release, manifest, signature = self.signed()
        self.open.side_effect = [release, response(manifest.read().replace(b': ', b' :')), signature]
        with self.assertRaises(client.InvalidRelease):
            client.latest(REPOSITORY, self.public)
        self.open.side_effect = [*self.signed()[:2], response(b'!' * 89)]
        with self.assertRaises(client.InvalidRelease):
            client.latest(REPOSITORY, self.public)

    def test_signed_manifest_binds_size_digest_name_repository_and_version(self):
        for change in (
            {'size': len(SAMPLE) + 1},
            {'size': True},
            {'sha256': 'bad'},
            {'file': '../setup.exe'},
            {'repository': 'other/repo'},
            {'version': '0.1.0'},
            {'approved': False},
        ):
            self.open.side_effect = self.signed({**self.manifest, **change})
            with self.assertRaises(client.InvalidRelease):
                client.latest(REPOSITORY, self.public)
        for assets in (
            [],
            self.release['assets'] * 2,
            [{**self.release['assets'][0], 'size': 2**31}, *self.release['assets'][1:]],
            [*self.release['assets'][:2], {**self.release['assets'][2], 'size': 300}],
        ):
            self.open.side_effect = [response({**self.release, 'assets': assets})]
            with self.assertRaises(client.InvalidRelease):
                client.latest(REPOSITORY, self.public)

    def test_unavailable_verifier_or_truncated_manifest_fails_closed(self):
        self.open.side_effect = self.signed()
        with patch.dict('sys.modules', {'cryptography.exceptions': None}):
            with self.assertRaises(client.ReleaseError):
                client.latest(REPOSITORY, self.public)
        self.open.side_effect = [response(self.release), response(b'{}')]
        with self.assertRaises(client.InvalidRelease):
            client.latest(REPOSITORY, self.public)

    def test_changed_approval_cannot_trigger_a_download(self):
        info = self.approved()
        self.open.side_effect = self.signed({**self.manifest, 'sha256': 'a' * 64})
        with self.assertRaises(client.InvalidRelease):
            client.download(REPOSITORY, self.public, info)
        self.assertEqual(self.open.call_args.args[0].full_url, DOWNLOAD + 'release-manifest.sig')

    def test_wrong_digest_or_length_never_returns_a_file(self):
        info = self.approved()
        for data in (SAMPLE[:-1], SAMPLE + b'!', b'!' + SAMPLE[1:]):
            self.open.side_effect = [*self.signed(), response(data)]
            output = BytesIO()
            with patch.object(client.tempfile, 'TemporaryFile', return_value=output):
                with self.assertRaises(client.InvalidRelease):
                    client.download(REPOSITORY, self.public, info)
            self.assertTrue(output.closed)
