from unittest.mock import patch
from urllib.parse import urlsplit

from django.core import signing
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from mail_integration.models import EmailProof, OutboundMail
from ..forms import ProfileForm
from ..models import ActivityLog, Company, User


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    PORTAL_BASE_URL='https://support.example.com',
    MAIL_FROM='no-reply@example.com',
    MAIL_SMTP_HOST='mail.example.com',
    MAIL_SMTP_SECURITY='ssl',
    MAIL_SMTP_USER='no-reply@example.com',
    MAIL_SMTP_PASSWORD='configured',
)
class ProfileIdentityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            'original',
            password='current-secret',
            first_name='Original',
            email='primary@example.com',
            company=Company.objects.create(name='Identity group'),
            must_change_password=False,
        )
        EmailProof.objects.create(user=self.user, address=self.user.email)
        self.client.force_login(self.user)

    def save_profile(self, **changes):
        self.user.refresh_from_db()
        data = {field: getattr(self.user, field) for field in ProfileForm.Meta.fields}
        if 'email' in changes:
            data['current_password'] = 'current-secret'
        data.update(changes)
        return self.client.post(reverse('profile_settings'), data)

    def change_link(self):
        row = OutboundMail.objects.filter(kind='email_change').latest('created_at')
        return urlsplit(next(line for line in row.body.splitlines() if line.startswith('https://'))).path

    def test_username_change_without_current_password_preserves_account_and_audit(self):
        original_pk, original_password = self.user.pk, self.user.password
        response = self.save_profile(username='renamed')
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'renamed')
        self.assertEqual(
            (self.user.pk, self.user.password, self.user.email), (original_pk, original_password, 'primary@example.com')
        )
        self.assertEqual(
            (self.user.is_staff, self.user.is_superuser, self.user.must_change_password), (False, False, False)
        )
        self.assertEqual(self.client.session['_auth_user_id'], str(original_pk))
        self.assertEqual(self.client.get(reverse('profile_settings')).status_code, 200)
        entry = ActivityLog.objects.get(action='profile_updated')
        self.assertEqual((entry.actor_id, entry.target_id), (original_pk, str(original_pk)))
        self.assertEqual(entry.details, {'before': {'username': 'original'}, 'after': {'username': 'renamed'}})
        self.assertNotIn('current-secret', str(list(ActivityLog.objects.values_list('details', flat=True))))

    def test_case_insensitive_identity_collisions_include_inactive_users(self):
        User.objects.create_user('Reserved', email='reserved@example.com', is_active=False)
        for changes in ({'username': 'reserved'}, {'username': 'Ｒｅｓｅｒｖｅｄ'}, {'email': 'RESERVED@example.com'}):
            response = self.save_profile(**changes)
            self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'primary@example.com')
        self.assertEqual(self.user.username, 'original')

    def test_email_change_requires_current_password_before_saving_or_sending(self):
        data = {field: getattr(self.user, field) for field in ProfileForm.Meta.fields}
        data.update(username='renamed', email='new@example.com')
        for password in (None, 'guess-secret'):
            with self.subTest(missing=password is None):
                if password is not None:
                    data['current_password'] = password
                response = self.client.post(reverse('profile_settings'), data)
                self.assertIn('current_password', response.context['form'].errors)
                self.assertNotContains(response, 'guess-secret')
                self.user.refresh_from_db()
                self.assertEqual(
                    (self.user.username, self.user.email, self.user.pending_email, self.user.email_change_token),
                    ('original', 'primary@example.com', '', None),
                )
                self.assertFalse(OutboundMail.objects.exists())
                self.assertFalse(ActivityLog.objects.filter(action='profile_updated').exists())

    def test_email_change_is_pending_until_owner_posts_valid_confirmation(self):
        response = self.save_profile(email='new@example.com')
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'primary@example.com')
        self.assertEqual(self.user.pending_email, 'new@example.com')
        self.assertTrue(EmailProof.objects.filter(user=self.user, address=self.user.email).exists())
        row = OutboundMail.objects.get(kind='email_change')
        self.assertEqual((row.recipient, row.cc, row.ticket_id), ('new@example.com', [], None))
        alert = OutboundMail.objects.get(kind='email_alert')
        self.assertEqual((alert.recipient, alert.cc, alert.ticket_id), ('primary@example.com', [], None))
        self.assertIn('pending', alert.body)
        for secret in (
            'new@example.com',
            str(self.user.email_change_token),
            self.user.get_session_auth_hash(),
            '/verify/',
        ):
            self.assertNotIn(secret, alert.body)
        self.assertContains(self.client.get(reverse('profile_settings')), 'name="current_password"')
        link = self.change_link()
        self.assertEqual(self.client.get(link).status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'primary@example.com')
        self.assertEqual(self.client.post(link).status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual((self.user.email, self.user.pending_email), ('new@example.com', ''))
        self.assertEqual(
            list(EmailProof.objects.filter(user=self.user).values_list('address', flat=True)), ['new@example.com']
        )
        self.assertEqual(self.client.post(link).status_code, 400)
        alerts = OutboundMail.objects.filter(kind='email_alert')
        self.assertEqual(alerts.count(), 2)
        self.assertEqual(set(alerts.values_list('recipient', 'status')), {('primary@example.com', 'pending')})
        completed = alerts.exclude(pk=alert.pk).get()
        self.assertIn('was changed', completed.body)
        self.assertNotIn('new@example.com', completed.body)
        self.assertNotIn('/verify/', completed.body)
        from mail_integration.services import process_outbox

        with patch('mail_integration.transport.send', return_value=b'Alert MIME'):
            self.assertEqual(process_outbox(), 2)
        self.assertEqual(set(alerts.values_list('recipient', 'status')), {('primary@example.com', 'sent')})

    def test_email_change_rejects_disabled_or_invalid_mail_without_orphaned_alerts(self):
        for overrides in ({'PORTAL_MAIL_ENABLED': False}, {'PORTAL_BASE_URL': 'http://unsafe.example.com'}):
            with self.settings(**overrides):
                self.assertEqual(self.save_profile(email='new@example.com').status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'primary@example.com')
        self.assertEqual(self.user.pending_email, '')
        self.assertFalse(OutboundMail.objects.filter(kind__in=['email_change', 'email_alert']).exists())

    def test_failed_profile_save_rolls_back_email_intent_and_alerts(self):
        from django.core.exceptions import ValidationError

        with patch('accounts.audit.record', side_effect=ValidationError('Profile save failed.')):
            self.assertEqual(self.save_profile(username='renamed', email='new@example.com').status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(
            (self.user.username, self.user.email, self.user.pending_email, self.user.email_change_token),
            ('original', 'primary@example.com', '', None),
        )
        self.assertFalse(OutboundMail.objects.filter(kind__in=['email_change', 'email_alert']).exists())

    def test_pending_email_cannot_receive_password_reset(self):
        self.save_profile(email='new@example.com')
        self.client.post(reverse('password_reset'), {'email': 'new@example.com'})
        self.assertFalse(OutboundMail.objects.filter(kind='reset').exists())
        self.client.post(reverse('password_reset'), {'email': 'primary@example.com'})
        self.assertEqual(OutboundMail.objects.get(kind='reset').recipient, 'primary@example.com')

    def test_change_link_rejects_other_owner_supersession_password_change_and_expiry(self):
        self.save_profile(email='first@example.com')
        first_link = self.change_link()
        other = User.objects.create_user('other', email='other@example.com', must_change_password=False)
        self.client.force_login(other)
        self.assertEqual(self.client.post(first_link).status_code, 400)
        self.client.force_login(self.user)
        self.save_profile(email='second@example.com')
        second_link = self.change_link()
        self.assertEqual(self.client.post(first_link).status_code, 400)
        with patch('django.core.signing.time.time', return_value=9999999999):
            self.assertEqual(self.client.post(second_link).status_code, 400)
        self.user.set_password('replacement-secret')
        self.user.save(update_fields=['password'])
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(second_link).status_code, 400)

    def test_confirmation_rechecks_reserved_address(self):
        self.save_profile(email='reserved@example.com')
        User.objects.create_user('reservation', email='reserved@example.com', is_active=False)
        self.assertEqual(self.client.post(self.change_link()).status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'primary@example.com')

    def test_ticket_verification_payload_cannot_verify_primary(self):
        EmailProof.objects.all().delete()
        token = signing.dumps(
            {'user': self.user.pk, 'email': self.user.email, 'ticket': None}, salt='email-verification'
        )
        self.assertEqual(self.client.post(reverse('verify_email', args=[token])).status_code, 400)
        self.assertFalse(EmailProof.objects.filter(user=self.user).exists())

    def test_admin_email_edit_clears_pending_identity_and_requests_new_primary_proof(self):
        self.save_profile(email='pending@example.com')
        admin = User.objects.create_user(
            'identity-admin', password='admin-secret', is_superuser=True, is_staff=True, must_change_password=False
        )
        self.client.force_login(admin)
        response = self.client.post(
            reverse('admin:accounts_user_change', args=[self.user.pk]),
            {
                'username': self.user.username,
                'first_name': 'Original',
                'last_name': '',
                'email': 'admin-new@example.com',
                'role': 'customer',
                'company': self.user.company_id,
                'is_active': 'on',
                'date_joined_0': '2026-01-01',
                'date_joined_1': '00:00:00',
                '_save': 'Save',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(
            (self.user.email, self.user.pending_email, self.user.email_change_token),
            ('admin-new@example.com', '', None),
        )
        self.assertFalse(EmailProof.objects.filter(user=self.user).exists())
        self.assertEqual(OutboundMail.objects.get(kind='verify').recipient, 'admin-new@example.com')
        self.assertEqual(OutboundMail.objects.get(kind='email_change').status, 'cancelled')
        alerts = OutboundMail.objects.filter(kind='email_alert')
        self.assertEqual(alerts.count(), 2)
        self.assertEqual(set(alerts.values_list('recipient', 'status')), {('primary@example.com', 'pending')})
        self.assertTrue(any('was changed' in body for body in alerts.values_list('body', flat=True)))

    def test_normal_verification_proves_only_current_primary_and_rejects_duplicate_identity(self):
        EmailProof.objects.all().delete()
        token = signing.dumps({'user': self.user.pk, 'email': self.user.email}, salt='email-verification')
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user('inactive-duplicate', email='PRIMARY@example.com', is_active=False)
        self.assertEqual(self.client.post(reverse('verify_email', args=[token])).status_code, 302)
        self.assertEqual(EmailProof.objects.get(user=self.user).address, self.user.email)

    @override_settings(PORTAL_MAIL_ENABLED=False)
    def test_admin_can_change_email_without_mail_connected(self):
        admin = User.objects.create_user('offline-admin', is_superuser=True, is_staff=True, must_change_password=False)
        self.client.force_login(admin)
        response = self.client.post(
            reverse('admin:accounts_user_change', args=[self.user.pk]),
            {
                'username': self.user.username,
                'first_name': 'Original',
                'last_name': '',
                'email': 'admin-new@example.com',
                'role': 'customer',
                'company': self.user.company_id,
                'is_active': 'on',
                'date_joined_0': '2026-01-01',
                'date_joined_1': '00:00:00',
                '_save': 'Save',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'admin-new@example.com')
        self.assertFalse(EmailProof.objects.filter(user=self.user).exists())
        self.assertFalse(OutboundMail.objects.exists())

    def test_failed_completion_alert_keeps_original_identity_and_proof(self):
        from django.core.exceptions import ValidationError

        self.assertEqual(self.save_profile(email='new@example.com').status_code, 302)
        with patch(
            'accounts.password_reset.queue_email_alert', side_effect=ValidationError('Alert could not be queued.')
        ):
            self.assertEqual(self.client.post(self.change_link()).status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual((self.user.email, self.user.pending_email), ('primary@example.com', 'new@example.com'))
        self.assertEqual(
            list(EmailProof.objects.filter(user=self.user).values_list('address', flat=True)), ['primary@example.com']
        )
        self.assertEqual(OutboundMail.objects.get(kind='email_change').status, 'pending')
        self.assertEqual(OutboundMail.objects.filter(kind='email_alert').count(), 1)

    def test_confirmation_cancels_stale_reset_and_verification_messages(self):
        from mail_integration.services import queue_verification

        EmailProof.objects.all().delete()
        queue_verification(self.user)
        self.client.post(reverse('password_reset'), {'email': self.user.email})
        self.save_profile(email='new@example.com')
        link = self.change_link()
        self.assertEqual(self.client.post(link).status_code, 302)
        for row in OutboundMail.objects.filter(kind__in=['verify', 'reset', 'email_change']):
            self.assertEqual((row.status, row.body, bytes(row.raw_mime)), ('cancelled', '', b''))

    def test_stale_password_reset_form_cannot_overwrite_confirmed_email(self):
        from django.core.exceptions import ValidationError
        from ..password_reset import ResetPasswordForm

        form = ResetPasswordForm(
            self.user, {'new_password1': 'replacement-secret', 'new_password2': 'replacement-secret'}
        )
        self.assertTrue(form.is_valid())
        User.objects.filter(pk=self.user.pk).update(email='changed@example.com')
        with self.assertRaises(ValidationError):
            form.save()
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'changed@example.com')
        self.assertTrue(self.user.check_password('current-secret'))

    def test_password_change_forms_cannot_overwrite_newer_identity(self):
        import uuid
        from django.core.exceptions import ValidationError
        from ..admin import PortalUserAdmin
        from ..views import InitialPasswordChangeView

        for form_class, data in (
            (
                InitialPasswordChangeView.form_class,
                {
                    'old_password': 'current-secret',
                    'new_password1': 'replacement-secret',
                    'new_password2': 'replacement-secret',
                },
            ),
            (
                PortalUserAdmin.change_password_form,
                {'password1': 'replacement-secret', 'password2': 'replacement-secret', 'usable_password': 'true'},
            ),
        ):
            with self.subTest(form=form_class):
                stale = User.objects.get(pk=self.user.pk)
                form = form_class(stale, data)
                self.assertTrue(form.is_valid(), form.errors)
                nonce = uuid.uuid4()
                User.objects.filter(pk=stale.pk).update(
                    email='changed@example.com', pending_email='pending@example.com', email_change_token=nonce
                )
                with self.assertRaises(ValidationError):
                    form.save()
                current = User.objects.get(pk=stale.pk)
                self.assertEqual(
                    (current.email, current.pending_email, current.email_change_token),
                    ('changed@example.com', 'pending@example.com', nonce),
                )
                self.assertTrue(current.check_password('current-secret'))
                User.objects.filter(pk=stale.pk).update(email='primary@example.com')

    def test_email_change_requests_are_limited_without_blocking_username_or_other_details(self):
        for _ in range(5):
            self.assertEqual(self.save_profile(email='new@example.com').status_code, 302)
        response = self.save_profile(email='blocked@example.com')
        self.assertEqual(response.status_code, 200)
        self.assertIn('email', response.context['form'].errors)
        self.assertNotIn('current_password', response.context['form'].errors)
        self.assertEqual(OutboundMail.objects.filter(kind='email_alert').count(), 5)
        self.assertEqual(self.save_profile(username='renamed').status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(
            (self.user.username, self.user.email, self.user.pending_email),
            ('renamed', 'primary@example.com', 'new@example.com'),
        )
        self.assertEqual(self.save_profile(first_name='Edited').status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Edited')

    def test_password_change_requires_current_password_and_preserves_pending_change_on_failure(self):
        self.save_profile(email='pending@example.com')
        self.user.refresh_from_db()
        original_token = self.user.email_change_token
        data = {'new_password1': 'replacement-secret', 'new_password2': 'replacement-secret'}
        for password in (None, 'guess-secret'):
            with self.subTest(missing=password is None):
                if password is not None:
                    data['old_password'] = password
                response = self.client.post(reverse('password_change'), data)
                self.assertIn('old_password', response.context['form'].errors)
                self.assertNotContains(response, 'guess-secret')
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password('current-secret'))
                self.assertEqual(self.user.email_change_token, original_token)
                self.assertEqual(OutboundMail.objects.get(kind='email_change').status, 'pending')

    def test_password_change_keeps_session_and_cancels_pending_email_change(self):
        response = self.client.get(reverse('password_change'))
        self.assertContains(response, 'name="old_password"')
        self.save_profile(email='pending@example.com')
        response = self.client.post(
            reverse('password_change'),
            {
                'old_password': 'current-secret',
                'new_password1': 'replacement-secret',
                'new_password2': 'replacement-secret',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('replacement-secret'))
        self.assertEqual(
            (self.user.email, self.user.pending_email, self.user.email_change_token), ('primary@example.com', '', None)
        )
        self.assertEqual(self.client.get(reverse('profile_settings')).status_code, 200)
        self.assertEqual(OutboundMail.objects.get(kind='email_change').status, 'cancelled')
        self.assertTrue(EmailProof.objects.filter(user=self.user, address=self.user.email).exists())

        admin = User.objects.create_user('password-admin', is_superuser=True, is_staff=True, must_change_password=False)
        self.client.force_login(admin)
        response = self.client.post(
            reverse('admin:auth_user_password_change', args=[self.user.pk]),
            {'password1': 'admin-replacement', 'password2': 'admin-replacement', 'usable_password': 'true'},
        )
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('admin-replacement'))
        self.assertTrue(self.user.must_change_password)
        self.assertEqual(self.user.email, 'primary@example.com')

    def test_admin_self_edit_cannot_bypass_portal_reauthentication(self):
        admin = User.objects.create_superuser(
            'self-admin', email='admin@example.com', password='admin-password', must_change_password=False
        )
        self.client.force_login(admin)
        url = reverse('admin:accounts_user_change', args=[admin.pk])
        self.assertNotIn('email', self.client.get(url).context['adminform'].form.fields)
        response = self.client.post(
            url,
            {
                'username': admin.username,
                'first_name': 'Updated',
                'last_name': '',
                'email': 'new@example.com',
                'role': 'admin',
                'is_active': 'on',
                'date_joined_0': '2026-01-01',
                'date_joined_1': '00:00:00',
                '_save': 'Save',
            },
        )
        self.assertEqual(response.status_code, 302)
        response = self.client.post(
            reverse('admin:auth_user_password_change', args=[admin.pk]),
            {'password1': 'replacement-secret', 'password2': 'replacement-secret', 'usable_password': 'true'},
        )
        self.assertRedirects(response, reverse('password_change'))
        admin.refresh_from_db()
        self.assertEqual((admin.first_name, admin.email), ('Updated', 'admin@example.com'))
        self.assertTrue(admin.check_password('admin-password'))
        self.assertFalse(OutboundMail.objects.exists())

    def test_password_change_rejects_weak_or_mismatched_new_passwords(self):
        for password1, password2 in (('123', '123'), ('replacement-secret', 'different-secret')):
            with self.subTest(password1=password1):
                response = self.client.post(
                    reverse('password_change'),
                    {'old_password': 'current-secret', 'new_password1': password1, 'new_password2': password2},
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn('new_password2', response.context['form'].errors)
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password('current-secret'))

    def test_profile_identity_and_password_changes_require_sign_in_and_csrf(self):
        profile_data = {field: getattr(self.user, field) for field in ProfileForm.Meta.fields}
        profile_data['username'] = 'renamed'
        profile_data['email'] = 'new@example.com'
        password_data = {'new_password1': 'replacement-secret', 'new_password2': 'replacement-secret'}
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.client.logout()
        for route, data in (('profile_settings', profile_data), ('password_change', password_data)):
            with self.subTest(route=route):
                url = reverse(route)
                self.assertRedirects(self.client.post(url, data), reverse('login') + '?next=' + url)
                self.assertEqual(csrf_client.post(url, data).status_code, 403)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'original')
        self.assertTrue(self.user.check_password('current-secret'))
        self.assertEqual((self.user.email, self.user.pending_email), ('primary@example.com', ''))
        self.assertFalse(OutboundMail.objects.filter(kind__in=['email_change', 'email_alert']).exists())

    def test_initial_password_change_requires_temporary_password_to_unblock_profile(self):
        self.user.must_change_password = True
        self.user.save(update_fields=['must_change_password'])
        self.assertRedirects(self.client.get(reverse('profile_settings')), reverse('password_change'))
        data = {'new_password1': 'replacement-secret', 'new_password2': 'replacement-secret'}
        response = self.client.post(reverse('password_change'), data)
        self.assertIn('old_password', response.context['form'].errors)
        self.user.refresh_from_db()
        self.assertTrue(self.user.must_change_password)
        response = self.client.post(reverse('password_change'), {**data, 'old_password': 'current-secret'})
        self.assertRedirects(response, reverse('home'))
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertTrue(self.user.check_password('replacement-secret'))
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))
        self.assertEqual(self.client.get(reverse('profile_settings')).status_code, 200)
