from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import User, SessionPolicy


class IdleSessionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('idle-user', must_change_password=False)
        self.client.force_login(self.user)

    def test_activity_renews_session_for_ten_hours(self):
        key = self.client.session.session_key
        Session.objects.filter(session_key=key).update(expire_date=timezone.now() + timedelta(minutes=1))
        response = self.client.get(reverse('session_activity'))
        self.assertEqual(response.status_code, 204)
        self.assertEqual(settings.SESSION_COOKIE_AGE, 36000)
        self.assertEqual(int(response.cookies[settings.SESSION_COOKIE_NAME]['max-age']), 36000)
        self.assertAlmostEqual(
            (Session.objects.get(session_key=key).expire_date - timezone.now()).total_seconds(), 36000, delta=5
        )
        self.assertIn('no-store', response['Cache-Control'])

    def test_expired_session_cannot_be_revived_by_activity(self):
        Session.objects.filter(session_key=self.client.session.session_key).update(
            expire_date=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(self.client.get(reverse('session_activity')).status_code, 401)
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response.url)

    def test_configured_timeout_reaches_cookie_and_browser(self):
        SessionPolicy.objects.create(pk=1, idle_timeout_hours=2)
        response = self.client.get(reverse('session_activity'))
        self.assertEqual(response['X-Session-Idle-Seconds'], '7200')
        self.assertEqual(int(response.cookies[settings.SESSION_COOKIE_NAME]['max-age']), 7200)
        response = self.client.get(reverse('portal_settings'))
        self.assertEqual(response.context['session_idle_seconds'], 7200)

    def test_shortened_policy_expires_an_already_idle_session(self):
        session = self.client.session
        session['last_activity_at'] = (timezone.now() - timedelta(hours=3)).timestamp()
        session.save()
        SessionPolicy.objects.create(pk=1, idle_timeout_hours=2)
        self.assertEqual(self.client.get(reverse('session_activity')).status_code, 401)


class SessionPolicySettingsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('timeout-admin', is_superuser=True, must_change_password=False)
        self.client.force_login(self.admin)

    def test_admin_can_save_timeout_and_change_is_audited(self):
        from tickets.models import ConfigurationEvent

        response = self.client.post(reverse('session_policy_settings'), {'idle_timeout_hours': 4})
        self.assertRedirects(response, reverse('session_policy_settings'))
        self.assertEqual(SessionPolicy.objects.get(pk=1).idle_timeout_hours, 4)
        self.assertEqual(ConfigurationEvent.objects.get().after, {'idle_timeout_hours': 4})

    def test_invalid_timeout_is_not_saved(self):
        for value in ['', '0', '-1', '169', '1.5']:
            with self.subTest(value=value):
                response = self.client.post(reverse('session_policy_settings'), {'idle_timeout_hours': value})
                self.assertTrue(response.context['form'].errors)
                self.assertFalse(SessionPolicy.objects.exists())

    def test_admin_can_restore_default_despite_invalid_input(self):
        from tickets.models import ConfigurationEvent

        SessionPolicy.objects.create(pk=1, idle_timeout_hours=4)
        response = self.client.post(reverse('session_policy_settings'), {'action': 'reset', 'idle_timeout_hours': ''})
        self.assertRedirects(response, reverse('session_policy_settings'))
        self.assertEqual(SessionPolicy.objects.get(pk=1).idle_timeout_hours, 10)
        event = ConfigurationEvent.objects.get()
        self.assertEqual(event.before, {'idle_timeout_hours': 4})
        self.assertEqual(event.after, {'idle_timeout_hours': 10})
        self.assertNotContains(self.client.get(reverse('session_policy_settings')), 'Choose 1')

    def test_support_and_customers_cannot_change_policy(self):
        from django.contrib.auth.models import Group

        for support in [False, True]:
            user = User.objects.create_user(f'timeout-user-{support}', must_change_password=False)
            if support:
                user.groups.add(Group.objects.get_or_create(name='Support')[0])
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('session_policy_settings')).status_code, 403)
            self.assertEqual(
                self.client.post(reverse('session_policy_settings'), {'idle_timeout_hours': 4}).status_code, 403
            )
            self.assertEqual(self.client.post(reverse('session_policy_settings'), {'action': 'reset'}).status_code, 403)
        self.assertFalse(SessionPolicy.objects.exists())
