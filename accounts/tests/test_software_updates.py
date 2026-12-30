from datetime import timedelta
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import software_updates as updates
from accounts.models import ActivityLog, User
from accounts.release_client import InvalidRelease, ReleaseError
from config.runtime_guard import single_instance
from mail_integration.management.commands.process_mail import Command


@override_settings(PORTAL_UPDATE_REPOSITORY='example/portal', PORTAL_UPDATE_PUBLIC_KEY='test-public')
class SoftwareUpdatesTests(TestCase):
    def setUp(self):
        self.url = reverse('software_updates')
        self.admin = User.objects.create_user('operator', is_superuser=True, must_change_password=False)
        self.client.force_login(self.admin)
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.cache = self.root / 'logs/software-updates.json'
        self.enterContext(patch.object(updates, '_cache_path', return_value=self.cache))
        self.latest = self.enterContext(patch.object(updates.releases, 'latest'))
        self.download = self.enterContext(patch.object(updates.releases, 'download'))
        self.release = {
            'version': '2.1.0',
            'url': 'https://github.com/example/portal/releases/tag/v2.1.0',
            'notes': '<script>alert(1)</script>',
            'verified': True,
            'filename': 'TicketSupportSetup-2.1.0-x64.exe',
            'size': 6,
            'sha256': 'a' * 64,
        }
        self.latest.return_value = self.release
        self.form = {'action': 'download', 'version': '2.1.0'}

    def installed(self):
        app = self.root / 'Application'
        app.mkdir()
        version = '0.5.0-preview'
        (app / 'VERSION').write_text(version, encoding='ascii')
        info = {'product': 'Ticket Support System', 'platform': 'Windows x64', 'version': version}
        (self.root / 'Manifest.json').write_text(json.dumps(info))
        self.enterContext(override_settings(BASE_DIR=app))
        self.enterContext(patch.object(updates, 'native_pilot', return_value=True))

    def test_only_active_administrators_can_view_check_or_download(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), reverse('login') + '?next=' + self.url)
        for staff in (False, True):
            user = User.objects.create_user(f'user{staff}', is_staff=staff, must_change_password=False)
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, {'action': 'check'}).status_code, 403)
            self.assertEqual(self.client.post(self.url, self.form).status_code, 403)
            self.assertNotContains(self.client.get(reverse('portal_settings')), 'Software updates')
        self.admin.is_active = False
        self.admin.save()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url, {'action': 'check'}).status_code, 302)
        self.latest.assert_not_called()
        self.download.assert_not_called()

    def test_post_requires_csrf_and_rejects_unknown_actions(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.url, {'action': 'check'}).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'action': 'install'}).status_code, 400)
        self.latest.assert_not_called()

    def test_manual_check_and_cached_notification(self):
        response = self.client.get(self.url)
        self.assertEqual(response.context['update']['status'], 'unchecked')
        self.assertIn('no-store', response['Cache-Control'])
        self.latest.assert_not_called()
        response = self.client.post(self.url, {'action': 'check', 'repository': 'other/repo'}, follow=True)
        self.assertContains(response, 'Update available')
        self.assertContains(response, '&lt;script&gt;')
        self.assertNotContains(response, self.release['notes'])
        self.assertNotContains(response, 'Download installer')
        self.assertContains(self.client.get(reverse('portal_settings')), 'Version 2.1.0 is available')
        self.assertEqual(self.client.post(self.url, self.form, secure=True).status_code, 403)
        self.download.assert_not_called()
        self.latest.assert_called_once_with('example/portal', 'test-public')
        event = ActivityLog.objects.get(action='software_update_check')
        self.assertEqual(event.details, {'result': 'checked'})

    def test_daily_and_manual_checks_share_deadline_and_lock(self):
        now = timezone.now()
        with patch.object(updates.timezone, 'now', return_value=now) as clock:
            with single_instance('software-updates:' + str(self.cache)):
                self.assertEqual(updates.check_updates(), 'busy')
            self.assertEqual(updates.check_updates(), 'checked')
            self.assertEqual(updates.check_updates(manual=True), 'recent')
            clock.return_value = now + timedelta(hours=23)
            self.assertEqual(updates.check_updates(), 'recent')
            self.assertEqual(updates.check_updates(manual=True), 'checked')
            clock.return_value += timedelta(days=1)
            self.assertEqual(updates.check_updates(), 'checked')
        self.assertEqual(self.latest.call_count, 3)

    def test_only_the_recurring_mail_worker_starts_checks(self):
        with (
            patch.object(Command, '_heartbeat'),
            patch('mail_integration.management.commands.process_mail.start_daily_checks') as start,
            patch(
                'mail_integration.management.commands.process_mail.close_old_connections', side_effect=KeyboardInterrupt
            ),
        ):
            for interval, deadlines in ((0, False), (30, True), (30, False)):
                Command(stdout=StringIO()).run_cycles(interval, deadlines)
            start.assert_called_once_with()

    def test_background_check_survives_an_unexpected_error(self):
        with patch.object(updates, 'Thread') as thread:
            updates.start_daily_checks()
            thread.return_value.start.assert_called_once_with()
            run = thread.call_args.kwargs['target']
        self.latest.side_effect = Exception('private error')
        with (
            patch.object(updates.time, 'sleep', side_effect=KeyboardInterrupt),
            self.assertLogs(updates.__name__) as log,
            self.assertRaises(KeyboardInterrupt),
        ):
            run()
        self.assertNotIn('private error', str(log.output))

    @override_settings(PORTAL_UPDATE_AUTOMATIC=False)
    def test_disabled_worker_still_allows_manual_check(self):
        with patch.object(updates, 'Thread') as thread:
            updates.start_daily_checks()
            thread.assert_not_called()
        self.assertEqual(updates.check_updates(), 'disabled')
        self.assertEqual(updates.check_updates(manual=True), 'checked')

    def test_update_source_and_signing_key_are_server_controlled(self):
        updates.check_updates()
        for repo in ('', 'https://other.invalid', 'name@other/repo'):
            with self.settings(PORTAL_UPDATE_REPOSITORY=repo):
                self.assertEqual(updates.check_updates(manual=True), 'disabled')
                self.assertEqual(self.client.get(self.url).context['update']['status'], 'unconfigured')
        with self.settings(PORTAL_UPDATE_REPOSITORY='other/team'):
            self.assertEqual(updates.available_version(), '')
        with self.settings(PORTAL_UPDATE_PUBLIC_KEY='changed'):
            self.assertEqual(updates.available_version(), '')
        self.latest.assert_called_once()

    def test_no_release_older_release_and_unknown_local_version(self):
        self.latest.return_value = None
        updates.check_updates()
        self.assertEqual(self.client.get(self.url).context['update']['status'], 'no_release')
        self.cache.unlink()
        self.latest.return_value = dict(self.release, version='0.1.9')
        updates.check_updates()
        self.assertEqual(self.client.get(self.url).context['update']['status'], 'current')
        with self.settings(BASE_DIR=self.root):
            self.assertEqual(self.client.get(self.url).context['update']['status'], 'unknown')
        self.assertEqual(updates.available_version(), '')

    def test_cache_tampering_storage_failure_and_corruption_are_safe(self):
        updates.check_updates()
        self.cache.write_text(self.cache.read_text() + 'x')
        self.assertEqual(updates.available_version(), '')
        self.cache.write_bytes(b'\xff')
        self.assertEqual(self.client.get(self.url).context['update']['status'], 'unchecked')
        with patch.object(updates, '_save', side_effect=OSError):
            self.assertEqual(updates.check_updates(), 'storage')
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_offline_or_invalid_response_retains_previous_result_and_blocks_download(self):
        self.installed()
        now = timezone.now()
        with patch.object(updates.timezone, 'now', return_value=now) as clock:
            updates.check_updates()
            for error, status in ((ReleaseError, 'unavailable'), (InvalidRelease, 'invalid')):
                clock.return_value += timedelta(days=1)
                self.latest.side_effect = error('sensitive error')
                self.assertEqual(updates.check_updates(), status)
                self.assertEqual(updates.check_updates(), 'recent')
                self.client.force_login(self.admin)
                response = self.client.get(self.url, secure=True)
                data = response.context['update']
                self.assertEqual(data['checked_at'], now)
                self.assertEqual(data['latest'], '2.1.0')
                self.assertFalse(data['can_download'])
                self.assertNotContains(response, 'sensitive error')
                self.assertEqual(self.client.post(self.url, self.form, secure=True).status_code, 403)
        self.download.assert_not_called()

    def test_installer_download_requires_verified_source_origin_and_exact_version(self):
        self.installed()
        updates.check_updates()
        self.assertNotContains(self.client.get(self.url), 'Download installer')
        self.assertContains(self.client.get(self.url, HTTP_HOST='localhost'), 'Download installer')
        remote = self.client.get(self.url, HTTP_HOST='localhost', REMOTE_ADDR='192.0.2.3')
        self.assertNotContains(remote, 'Download installer')
        self.assertEqual(self.client.post(self.url, self.form).status_code, 403)
        self.assertEqual(self.client.post(self.url, dict(self.form, version='3.0.0'), secure=True).status_code, 403)
        self.download.assert_not_called()
        self.download.return_value = BytesIO(b'sample')
        response = self.client.post(self.url, dict(self.form, url='https://other.invalid/'), secure=True)
        self.assertEqual(b''.join(response.streaming_content), b'sample')
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertIn(self.release['filename'], response['Content-Disposition'])
        self.assertIn('no-store', response['Cache-Control'])
        self.download.assert_called_once_with('example/portal', 'test-public', self.release)
        self.assertEqual(ActivityLog.objects.get(action='software_update_download').details, {'version': '2.1.0'})

    def test_failed_verification_returns_no_file(self):
        self.installed()
        updates.check_updates()
        self.download.side_effect = InvalidRelease('sensitive')
        response = self.client.post(self.url, self.form, secure=True, follow=True)
        self.assertContains(response, 'Download could not be verified')
        self.assertNotContains(response, 'sensitive')
        self.assertNotIn('Content-Disposition', response)

    @override_settings(PORTAL_UPDATE_PUBLIC_KEY='')
    def test_missing_key_is_notification_only(self):
        self.installed()
        self.latest.return_value = {'version': '2.1.0', 'verified': False}
        updates.check_updates()
        self.assertEqual(updates.available_version(), '2.1.0')
        self.assertEqual(self.client.post(self.url, self.form, secure=True).status_code, 403)
        self.download.assert_not_called()
