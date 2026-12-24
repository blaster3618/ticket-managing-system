import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import ActivityLog, User
from ..configuration import read_configuration, save_configuration, settings as mail_settings
from ..forms import EmailConfigurationForm
from ..models import OutboundMail
from ..services import process_outbox
from ..transport import send


class EmailConfigurationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            'mail-admin', email='admin@example.com', is_superuser=True, must_change_password=False
        )
        cls.staff = User.objects.create_user('mail-staff', email='staff@example.com', must_change_password=False)
        cls.customer = User.objects.create_user(
            'mail-customer', email='customer@example.com', must_change_password=False
        )
        support, _ = Group.objects.get_or_create(name='Support')
        support.user_set.add(cls.staff)

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='aureus-mail-config-test-')
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'mail-settings.json'
        self.values = {
            'PORTAL_MAIL_ENABLED': True,
            'PORTAL_BASE_URL': 'https://portal.example.com',
            'MAIL_FROM': 'support@example.com',
            'MAIL_SUPPORT_ADDRESS': 'team@example.com',
            'MAIL_SENT_FOLDER': 'Sent',
            'MAIL_TRUSTED_AUTHSERV': '',
            'MAIL_IMAP_FOLDER': 'INBOX',
            'MAIL_SUPPORT_IMAP_FOLDER': 'INBOX',
        }
        for prefix in ('MAIL_SMTP_', 'MAIL_IMAP_', 'MAIL_SUPPORT_IMAP_'):
            self.values.update(
                {
                    prefix + key: value
                    for key, value in {
                        'HOST': 'smtp.example.com' if prefix == 'MAIL_SMTP_' else '',
                        'PORT': 465 if prefix == 'MAIL_SMTP_' else 993,
                        'SECURITY': 'ssl',
                        'USER': 'smtp-user@example.com' if prefix == 'MAIL_SMTP_' else '',
                        'PASSWORD': 'stored-password-private' if prefix == 'MAIL_SMTP_' else '',
                        'OAUTH2_TOKEN': '',
                    }.items()
                }
            )
        override = override_settings(**self.values, MAIL_CONFIGURATION_FILE=self.path, PORTAL_MAIL_PAUSED=False)
        override.enable()
        self.addCleanup(override.disable)
        self.url = reverse('email_settings')
        self.client.force_login(self.admin)

    def payload(self, **changes):
        values = {**self.values, 'action': 'save_configuration'}
        for key in self.values:
            if key.endswith(('_PASSWORD', '_OAUTH2_TOKEN')):
                values[key] = ''
        values.update(changes)
        return values

    def outgoing(self):
        return OutboundMail.objects.create(
            kind='email_alert',
            user=self.customer,
            recipient=self.customer.email,
            dedup_key='configuration-test',
            subject='Test account alert',
            body='Example account alert.',
            rfc_message_id='<configuration-test@example.com>',
        )

    def test_only_admin_can_change_configuration(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 403)
        self.client.force_login(self.staff)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="MAIL_SMTP_PASSWORD"')
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 403)
        self.assertFalse(self.path.exists())
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 302)
        self.assertTrue(self.path.is_file())

    def test_saved_configuration_reopens_without_exposing_credentials(self):
        response = self.client.post(
            self.url, self.payload(MAIL_FROM='new-sender@example.com', MAIL_SMTP_PASSWORD='new-password-private')
        )
        self.assertEqual(response.status_code, 302)
        response = self.client.get(self.url)
        self.assertContains(response, 'new-sender@example.com')
        self.assertContains(response, 'name="MAIL_SMTP_PASSWORD"')
        self.assertNotContains(response, 'new-password-private')
        self.assertNotContains(response, 'stored-password-private')
        self.assertEqual(read_configuration()[0]['MAIL_SMTP_PASSWORD'], 'new-password-private')
        self.assertFalse(response.context['configuration_form']['MAIL_SMTP_PASSWORD'].value())

    def test_credentials_are_not_in_invalid_form_output_or_audit_records(self):
        response = self.client.post(
            self.url, self.payload(MAIL_SMTP_PORT=70000, MAIL_SMTP_PASSWORD='rejected-password-private')
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'rejected-password-private')
        self.assertFalse(self.path.exists())
        response = self.client.post(self.url, self.payload(MAIL_SMTP_PASSWORD='accepted-password-private'))
        self.assertEqual(response.status_code, 302)
        logs = list(ActivityLog.objects.filter(actor=self.admin).values('action', 'details'))
        self.assertTrue(any('email' in row['action'] or 'mail' in row['action'] for row in logs))
        for secret in ('stored-password-private', 'rejected-password-private', 'accepted-password-private'):
            self.assertNotIn(secret, json.dumps(logs))

    def test_blank_credentials_keep_the_current_password(self):
        save_configuration({**self.values, 'MAIL_SMTP_PASSWORD': 'saved-password-private'})
        form = EmailConfigurationForm(self.payload())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.values['MAIL_SMTP_PASSWORD'], 'saved-password-private')

    def test_password_and_token_replacements_clear_the_other_authentication_method(self):
        save_configuration({**self.values, 'MAIL_SMTP_PASSWORD': '', 'MAIL_SMTP_OAUTH2_TOKEN': 'saved-token-private'})
        form = EmailConfigurationForm(self.payload(MAIL_SMTP_PASSWORD='replacement-password'))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(
            (form.values['MAIL_SMTP_PASSWORD'], form.values['MAIL_SMTP_OAUTH2_TOKEN']), ('replacement-password', '')
        )
        save_configuration(self.values)
        form = EmailConfigurationForm(self.payload(MAIL_SMTP_OAUTH2_TOKEN='replacement-token'))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(
            (form.values['MAIL_SMTP_PASSWORD'], form.values['MAIL_SMTP_OAUTH2_TOKEN']), ('', 'replacement-token')
        )

    def test_changed_host_or_user_requires_credentials_again(self):
        for field, value in [('MAIL_SMTP_HOST', 'other.example.com'), ('MAIL_SMTP_USER', 'other@example.com')]:
            with self.subTest(field=field):
                form = EmailConfigurationForm(self.payload(**{field: value}))
                self.assertFalse(form.is_valid())
                self.assertIn('MAIL_SMTP_PASSWORD', form.errors)
                form = EmailConfigurationForm(self.payload(**{field: value, 'MAIL_SMTP_PASSWORD': 'replacement'}))
                self.assertTrue(form.is_valid(), form.errors)

    def test_invalid_network_and_portal_values_never_replace_saved_configuration(self):
        save_configuration(self.values)
        original = self.path.read_bytes()
        for field, value in [
            ('MAIL_SMTP_PORT', 0),
            ('MAIL_SMTP_PORT', 65536),
            ('MAIL_SMTP_HOST', 'https://smtp.example.com/path'),
            ('MAIL_SMTP_HOST', 'smtp.example.com:465'),
            ('MAIL_SMTP_SECURITY', 'none'),
            ('MAIL_IMAP_SECURITY', 'plain'),
            ('PORTAL_BASE_URL', 'http://portal.example.com'),
            ('PORTAL_BASE_URL', 'https://user:password@portal.example.com'),
            ('PORTAL_BASE_URL', 'https://portal.example.com/path'),
            ('MAIL_IMAP_FOLDER', 'INBOX\r\nBAD'),
            ('MAIL_SENT_FOLDER', 'Sent\nBAD'),
            ('MAIL_SUPPORT_IMAP_FOLDER', 'INBOX\x00BAD'),
        ]:
            with self.subTest(field=field, value=value):
                response = self.client.post(self.url, self.payload(**{field: value}))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['configuration_form'].errors)
                self.assertEqual(self.path.read_bytes(), original)

    def test_disabled_configuration_is_saved_and_visible_on_next_request(self):
        payload = self.payload()
        payload.pop('PORTAL_MAIL_ENABLED')
        self.assertEqual(self.client.post(self.url, payload).status_code, 302)
        self.assertFalse(mail_settings.PORTAL_MAIL_ENABLED)
        response = self.client.get(self.url)
        self.assertFalse(response.context['configuration_form']['PORTAL_MAIL_ENABLED'].value())

    def test_atomic_write_failure_keeps_previous_settings_and_removes_temporary_file(self):
        save_configuration(self.values)
        original = self.path.read_bytes()
        with patch('mail_integration.configuration.os.replace', side_effect=OSError('Simulated disk failure')):
            with self.assertRaises(OSError):
                save_configuration({**self.values, 'MAIL_FROM': 'replacement@example.com'})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_malformed_settings_pause_sending_and_can_be_repaired_in_portal(self):
        row = self.outgoing()
        self.path.write_text('{malformed', encoding='utf-8')
        self.assertTrue(read_configuration()[1])
        self.assertFalse(mail_settings.PORTAL_MAIL_ENABLED)
        with patch('mail_integration.transport.send') as mocked_send:
            self.assertEqual(process_outbox(), 0)
        mocked_send.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.status, 'pending')
        response = self.client.get(self.url)
        self.assertContains(response, 'could not be read')
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 302)
        self.assertEqual(read_configuration()[1], '')
        self.assertTrue(mail_settings.PORTAL_MAIL_ENABLED)

    def test_incomplete_host_configuration_does_not_block_administrator_repair(self):
        from django.core.checks import WARNING
        from ..apps import mail_configuration

        with override_settings(MAIL_SMTP_HOST=''):
            checks = mail_configuration()
            self.assertTrue(checks)
            self.assertTrue(all(check.level == WARNING for check in checks))
            response = self.client.get(self.url)
            self.assertContains(response, 'Configure an SMTP host')
            self.assertEqual(
                self.client.post(self.url, self.payload(MAIL_SMTP_PASSWORD='replacement')).status_code, 302
            )

    def test_dynamic_reader_uses_environment_then_new_saved_configuration(self):
        self.assertEqual(mail_settings.MAIL_SMTP_HOST, 'smtp.example.com')
        save_configuration({**self.values, 'MAIL_SMTP_HOST': 'first.example.com'})
        first = mail_settings.snapshot()
        save_configuration({**self.values, 'MAIL_SMTP_HOST': 'second.example.com'})
        self.assertEqual(first.MAIL_SMTP_HOST, 'first.example.com')
        self.assertEqual(mail_settings.MAIL_SMTP_HOST, 'second.example.com')

    def test_smtp_uses_new_saved_configuration_without_restart(self):
        row = self.outgoing()
        save_configuration(
            {
                **self.values,
                'MAIL_SMTP_HOST': 'new-smtp.example.com',
                'MAIL_SMTP_PORT': 1465,
                'MAIL_SMTP_USER': 'new-user',
                'MAIL_SMTP_PASSWORD': 'new-password',
                'MAIL_FROM': 'new-from@example.com',
            }
        )
        with patch('mail_integration.transport.smtplib.SMTP_SSL') as smtp:
            smtp.return_value.sendmail.return_value = {}
            raw = send(row)
        self.assertEqual(smtp.call_args.args, ('new-smtp.example.com', 1465))
        smtp.return_value.login.assert_called_once_with('new-user', 'new-password')
        self.assertEqual(smtp.return_value.sendmail.call_args.args[:2], ('new-from@example.com', [self.customer.email]))
        self.assertIn(b'From: new-from@example.com', raw)

    def test_host_emergency_pause_overrides_enabled_saved_configuration(self):
        save_configuration(self.values)
        row = self.outgoing()
        with override_settings(PORTAL_MAIL_PAUSED=True):
            self.assertFalse(mail_settings.PORTAL_MAIL_ENABLED)
            with patch('mail_integration.transport.send') as mocked_send:
                self.assertEqual(process_outbox(), 0)
            mocked_send.assert_not_called()
            self.assertTrue(EmailConfigurationForm()['PORTAL_MAIL_ENABLED'].value())
        self.assertTrue(mail_settings.PORTAL_MAIL_ENABLED)
        row.refresh_from_db()
        self.assertEqual(row.status, 'pending')
