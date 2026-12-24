from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from mail_integration.models import OutboundMail
from mail_integration.services import process_outbox
from ..models import Company, User


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM='support@example.com',
    MAIL_SMTP_HOST='smtp.example.com',
    PORTAL_BASE_URL='https://support.example.com',
)
class WelcomeEmailTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'welcome-admin', email='admin@example.com', password='admin-password', must_change_password=False
        )
        self.company = Company.objects.create(name='Welcome customer')
        self.client.force_login(self.admin)

    def create_account(self):
        response = self.client.post(
            reverse('admin:accounts_user_add'),
            {
                'username': 'new-customer',
                'first_name': 'New',
                'last_name': 'Customer',
                'email': 'customer@example.com',
                'company': self.company.pk,
                'role': 'customer',
                '_save': 'Save',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'admin/accounts/initial_password.html')
        user = User.objects.get(username='new-customer')
        password = response.context['initial_password']
        self.assertEqual(len(password), 20)
        self.assertTrue(user.check_password(password))
        self.assertTrue(user.must_change_password)
        return user, OutboundMail.objects.get(kind='welcome'), password, response

    def test_admin_creation_queues_and_sends_original_credentials_only_to_account_email(self):
        user, row, password, response = self.create_account()
        self.assertContains(response, 'customer@example.com')
        self.assertContains(response, 'automatic delivery')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual((row.user_id, row.recipient, row.cc, row.status), (user.pk, user.email, [], 'pending'))
        self.assertIn(f'Username: {user.username}', row.body)
        self.assertIn(f'Temporary password: {password}', row.body)

        def deliver(message):
            self.assertEqual((message.recipient, message.cc), (user.email, []))
            self.assertIn(f'Username: {user.username}', message.body)
            self.assertIn(f'Temporary password: {password}', message.body)
            self.assertIn('Sign in: https://support.example.com/accounts/login/', message.body)
            self.assertIn('Best Regards,\nAureus Support Team', message.body)
            return b'Welcome MIME'

        with patch('mail_integration.transport.send', side_effect=deliver) as send:
            self.assertEqual(process_outbox(), 1)
        send.assert_called_once()
        row.refresh_from_db()
        user.refresh_from_db()
        self.assertEqual((row.status, row.body, row.attempts, row.sent_sync_status), ('sent', '', 1, 'skipped'))
        self.assertEqual(bytes(row.raw_mime), b'')
        self.assertTrue(user.check_password(password))

    @override_settings(PORTAL_MAIL_ENABLED=False)
    def test_disabled_mail_keeps_welcome_pending_and_password_usable(self):
        user, row, password, _ = self.create_account()
        with patch('mail_integration.transport.send') as send:
            self.assertEqual(process_outbox(), 0)
        send.assert_not_called()
        row.refresh_from_db()
        user.refresh_from_db()
        self.assertEqual((row.status, row.attempts), ('pending', 0))
        self.assertIn(f'Temporary password: {password}', row.body)
        self.assertTrue(user.check_password(password))

    def test_pending_welcome_uses_current_username_without_replacing_password(self):
        user, row, password, _ = self.create_account()
        original_hash = user.password
        User.objects.filter(pk=user.pk).update(username='renamed-customer')

        def deliver(message):
            self.assertIn('Username: renamed-customer', message.body)
            self.assertNotIn('Username: new-customer', message.body)
            self.assertIn(f'Temporary password: {password}', message.body)
            return b'Welcome MIME'

        with patch('mail_integration.transport.send', side_effect=deliver) as send:
            self.assertEqual(process_outbox(), 1)
        send.assert_called_once()
        user.refresh_from_db()
        self.assertEqual(user.password, original_hash)
        self.assertTrue(user.check_password(password))

    def test_changed_password_cancels_pending_credentials(self):
        user, row, _, _ = self.create_account()
        user.set_password('replacement-password')
        user.save(update_fields=['password'])
        with patch('mail_integration.transport.send') as send:
            self.assertEqual(process_outbox(), 0)
        send.assert_not_called()
        row.refresh_from_db()
        user.refresh_from_db()
        self.assertEqual((row.status, row.body, bytes(row.raw_mime)), ('cancelled', '', b''))
        self.assertTrue(user.check_password('replacement-password'))
