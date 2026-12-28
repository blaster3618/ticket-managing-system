import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from accounts.first_admin import FirstAdminForm
from accounts.models import ActivityLog, User


CODE = 'setup-code-from-host'
FORM = {
    'setup_code': CODE,
    'username': 'new-admin',
    'email': 'admin@example.com',
    'password1': 'first-test-password',
    'password2': 'first-test-password',
}


@patch.dict(os.environ, PORTAL_FIRST_ADMIN_SHA256=hashlib.sha256(CODE.encode()).hexdigest())
class FirstAdminTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST='127.0.0.1:8080')
        self.login = reverse('login')
        self.setup = reverse('first_admin')
        self.data = FORM

    def test_first_admin_can_sign_in_and_setup_closes(self):
        login = self.client.get(self.login)
        self.assertContains(login, '<meta name="ticket-portal" content="login">')
        self.assertContains(login, f'href="{self.setup}"')
        page = self.client.get(self.setup)
        self.assertContains(page, '.portable/first-admin.txt')
        self.assertNotContains(page, CODE)
        self.assertIn('no-store', page['Cache-Control'])
        self.assertRedirects(self.client.post(self.setup, self.data), self.login)
        user = User.objects.get()
        self.assertTrue(user.is_superuser and user.is_staff and user.is_active)
        self.assertFalse(user.must_change_password)
        self.assertNotIn(CODE, str(ActivityLog.objects.get(action='account_created').details))
        self.assertNotContains(self.client.get(self.login), self.setup)
        self.assertEqual(self.client.post(self.setup, self.data).status_code, 404)
        response = self.client.post(self.login, {'username': user.username, 'password': self.data['password1']})
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)

    def test_setup_needs_the_code_csrf_and_a_valid_password(self):
        csrf = Client(HTTP_HOST='localhost', enforce_csrf_checks=True)
        self.assertEqual(csrf.post(self.setup, self.data).status_code, 403)
        for changes in [{'setup_code': 'wrong-code'}, {'password1': 'short', 'password2': 'short'}]:
            with self.subTest(changes=changes):
                response = self.client.post(self.setup, {**self.data, **changes})
                self.assertTrue(response.context['form'].errors)
                self.assertNotContains(response, changes.get('setup_code', CODE))
                self.assertNotContains(response, self.data['password1'])
                self.assertFalse(User.objects.exists())

    def test_host_and_config_gate_both_login_link_and_setup(self):
        remote = Client()
        self.assertNotContains(remote.get(self.login), self.setup)
        self.assertEqual(remote.post(self.setup, self.data).status_code, 404)
        self.assertContains(remote.get(self.login, secure=True), self.setup)
        self.assertEqual(remote.get(self.setup, secure=True).status_code, 200)
        for digest in ['', 'not-a-digest']:
            with patch.dict(os.environ, PORTAL_FIRST_ADMIN_SHA256=digest):
                self.assertNotContains(self.client.get(self.login), self.setup)
                self.assertEqual(self.client.post(self.setup, self.data).status_code, 404)
        self.assertFalse(User.objects.exists())

    def test_existing_or_deleted_account_prevents_claiming_an_old_installation(self):
        user = User.objects.create_user('previous', is_active=False)
        self.assertEqual(self.client.get(self.setup).status_code, 404)
        user.delete()
        self.assertEqual(self.client.post(self.setup, self.data).status_code, 404)

    def test_rechecks_eligibility_before_saving(self):
        with patch('accounts.first_admin.setup_available', side_effect=[True, False]):
            self.assertEqual(self.client.post(self.setup, self.data).status_code, 404)
        self.assertFalse(User.objects.exists())


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL table locks.')
class FirstAdminRaceTests(TransactionTestCase):
    @patch.dict(os.environ, PORTAL_FIRST_ADMIN_SHA256=hashlib.sha256(CODE.encode()).hexdigest())
    def test_only_one_simultaneous_claim_succeeds(self):
        ready = Barrier(2, timeout=10)
        validate = FirstAdminForm.is_valid

        def validate_both(form):
            valid = validate(form)
            ready.wait()
            return valid

        def claim(name):
            data = {**FORM, 'username': name, 'email': f'{name}@example.com'}
            try:
                return Client(HTTP_HOST='localhost').post(reverse('first_admin'), data).status_code
            finally:
                connections.close_all()

        with patch.object(FirstAdminForm, 'is_valid', validate_both), ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(claim, ['admin1', 'admin2']), [302, 404])
        self.assertEqual(User.objects.count(), 1)
