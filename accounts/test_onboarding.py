from unittest.mock import patch
from django.test import TestCase, override_settings
from accounts.models import User, Company
from accounts.forms import PortalUserCreationForm
from mail_integration.models import OutboundMail
from mail_integration.services import process_outbox

@override_settings(PORTAL_MAIL_ENABLED=False)
class CustomerOnboardingTests(TestCase):
    def test_minimal_admin_creation_and_deferred_welcome(self):
        company = Company.objects.create(name='Onboarding test')
        admin = User.objects.create_superuser('onboarding-admin', password='Test-only-4927!', must_change_password=False)
        self.client.force_login(admin)
        data = {'username':'new-customer', 'company':company.pk, 'email':'new@example.test'}
        response = self.client.post('/admin/accounts/user/add/', data)
        self.assertEqual(response.status_code, 200)
        password = response.context["initial_password"]
        self.assertIn("no-store", response["Cache-Control"])
        user = User.objects.get(username='new-customer')
        self.assertEqual(user.role, 'customer')
        self.assertTrue(user.check_password(password))
        self.assertTrue(user.must_change_password)
        row = OutboundMail.objects.get(user=user)
        self.assertIn(password, row.body)
        self.assertEqual(process_outbox(), 0)
        with override_settings(DEBUG=True, PORTAL_MAIL_ENABLED=True, MAIL_SMTP_HOST='smtp.example.test', MAIL_FROM='support@example.test', PORTAL_BASE_URL='http://localhost:8000'):
            with patch('mail_integration.transport.send') as send:
                self.assertEqual(process_outbox(), 1)
                delivered = send.call_args.args[0]
                self.assertEqual(delivered.recipient, user.email)
                self.assertEqual(process_outbox(), 0)
        row.refresh_from_db(); user.refresh_from_db()
        self.assertEqual(row.status, 'sent')
        self.assertEqual(row.body, '')
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.must_change_password)
        duplicate = PortalUserCreationForm(data={**data, 'username':'different'})
        self.assertFalse(duplicate.is_valid())
        self.assertIn('email', duplicate.errors)

    @override_settings(DEBUG=True, PORTAL_MAIL_ENABLED=True, MAIL_SMTP_HOST='smtp.example.test', MAIL_FROM='support@example.test', PORTAL_BASE_URL='http://localhost:8000')
    def test_delivered_password_matches_and_requires_change(self):
        from mail_integration.services import queue_welcome
        user = User.objects.create_user('welcome-user', email='welcome@example.test')
        password = 'Generated-test-password-891!'
        user.set_password(password)
        user.save()
        queue_welcome(user, password)
        queue_welcome(user, password)
        bodies = []
        with patch('mail_integration.transport.send', side_effect=lambda row: bodies.append(row.body)):
            self.assertEqual(process_outbox(), 1)
        password = bodies[0].split('Temporary password: ')[1].splitlines()[0]
        user.refresh_from_db()
        self.assertTrue(user.check_password(password))
        self.assertIn('Username: welcome-user', bodies[0])
        self.client.force_login(user)
        self.assertRedirects(self.client.get('/'), '/accounts/password-change/', fetch_redirect_response=False)

    @override_settings(DEBUG=True, PORTAL_MAIL_ENABLED=True, MAIL_SMTP_HOST='smtp.example.test', MAIL_FROM='support@example.test', PORTAL_BASE_URL='http://localhost:8000')
    def test_admin_reset_works_without_mail_and_cancels_old_credentials(self):
        from mail_integration.services import queue_welcome
        user = User.objects.create_user('reset-user', email='reset@example.test', password='Initial-test-password-827!', must_change_password=False)
        queue_welcome(user, 'Initial-test-password-827!')
        admin = User.objects.create_superuser('reset-admin', password='Admin-test-287!', must_change_password=False)
        self.client.force_login(admin)
        response = self.client.post(f'/admin/accounts/user/{user.pk}/password/', {'password1':'Changed-test-password-718!', 'password2':'Changed-test-password-718!', 'usable_password':'true'})
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.check_password('Changed-test-password-718!'))
        self.assertTrue(user.must_change_password)
        with patch('mail_integration.transport.send') as send:
            self.assertEqual(process_outbox(), 0)
            send.assert_not_called()
        row = OutboundMail.objects.get(user=user)
        self.assertEqual(row.status, 'cancelled')
        self.assertEqual(row.body, '')
