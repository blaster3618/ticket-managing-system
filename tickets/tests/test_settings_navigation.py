from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

from accounts.models import User


class SettingsNavigationTests(TestCase):
    def settings_for(self, *, support=False, admin=False, export=False):
        user = User.objects.create_user('settings-user', is_superuser=admin, must_change_password=False)
        if support:
            user.groups.add(Group.objects.get_or_create(name='Support')[0])
        if export:
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label='tickets', codename='export_reports')
            )
        self.client.force_login(user)
        response = self.client.get(reverse('portal_settings'))
        self.assertEqual(response.status_code, 200)
        return response

    def assert_link(self, response, route, visible=True):
        assertion = self.assertContains if visible else self.assertNotContains
        assertion(response, f'href="{reverse(route)}"')

    def assert_current_waiting_navigation(self, response):
        waiting = next(item for item in response.context['navigation_items'] if item['value'] == 'waiting')
        self.assertEqual([item['value'] for item in waiting['children']], ['needs_response', 'pending_customer'])
        self.assertContains(response, 'Awaiting support')
        self.assertContains(response, 'Awaiting customer')
        self.assertNotContains(response, 'Awaiting third party')
        self.assertNotContains(response, '?queue=waiting_third_party')

    def test_customer_sidebar_only_shows_current_waiting_queues(self):
        self.assert_current_waiting_navigation(self.settings_for())

    def test_support_sidebar_only_shows_current_waiting_queues(self):
        self.assert_current_waiting_navigation(self.settings_for(support=True))

    def test_admin_settings_group_actions_by_task(self):
        response = self.settings_for(admin=True)
        self.assertContains(response, 'Search all settings')
        expected = {
            'People &amp; access': ['admin:index', 'customer_group_settings', 'session_policy_settings'],
            'Cases': ['category_settings', 'component_settings', 'case_policy_settings', 'upload_policy_settings'],
            'Workspace': ['portal_logo_settings', 'email_settings'],
            'System': ['database_settings', 'software_updates'],
            'Audit &amp; reports': ['activity_log', 'reports'],
            'Personal': ['profile_settings', 'password_change'],
        }
        sections = response.content.decode().split('<section class="settings-group"')[1:]
        self.assertEqual(len(sections), len(expected))
        for section, (heading, routes) in zip(sections, expected.items()):
            self.assertIn(f'>{heading}</h2>', section)
            for route in routes:
                self.assertIn(f'href="{reverse(route)}"', section)

    def test_settings_details_return_to_their_section(self):
        self.settings_for(admin=True)
        for route, section in [
            ('session_policy_settings', 'people'),
            ('category_settings', 'cases'),
            ('component_settings', 'cases'),
            ('email_settings', 'workspace'),
            ('software_updates', 'system'),
            ('activity_log', 'audit'),
            ('profile_settings', 'personal'),
        ]:
            with self.subTest(route=route):
                page = self.client.get(reverse(route))
                self.assertContains(page, f'href="{reverse("portal_settings")}#{section}"')
                if route == 'email_settings':
                    self.assertContains(page, 'href="#incoming"')
                    self.assertContains(page, 'href="?state=accepted#incoming"')
                if route in ('category_settings', 'component_settings'):
                    self.assertContains(page, '<details class="remove-choice">')
                    self.assertContains(page, 'Confirm removal')

    def test_support_sees_case_configuration_without_admin_or_export_links(self):
        response = self.settings_for(support=True)
        self.assertContains(response, 'Search all settings')
        for route in ['category_settings', 'component_settings', 'email_settings']:
            self.assert_link(response, route)
        for route in [
            'session_policy_settings',
            'case_policy_settings',
            'upload_policy_settings',
            'activity_log',
            'reports',
            'customer_group_settings',
            'portal_logo_settings',
            'database_settings',
            'software_updates',
            'admin:index',
        ]:
            self.assert_link(response, route, visible=False)
        self.assertNotContains(response, '>Audit &amp; reports</h2>')

    def test_support_with_export_permission_sees_reports_but_not_activity_log(self):
        response = self.settings_for(support=True, export=True)
        self.assertContains(response, '>Audit &amp; reports</h2>')
        self.assert_link(response, 'reports')
        self.assert_link(response, 'activity_log', visible=False)

    def test_customer_only_sees_personal_settings_even_with_export_permission(self):
        response = self.settings_for(export=True)
        self.assertContains(response, '>Personal</h2>')
        self.assertNotContains(response, 'Search all settings')
        self.assertNotContains(response, 'settings.js')
        self.assert_link(response, 'profile_settings')
        self.assert_link(response, 'password_change')
        for heading in ['People &amp; access', 'Cases', 'Workspace', 'System', 'Audit &amp; reports']:
            self.assertNotContains(response, f'>{heading}</h2>')
        for route in [
            'category_settings',
            'component_settings',
            'email_settings',
            'reports',
            'activity_log',
            'customer_group_settings',
            'portal_logo_settings',
            'database_settings',
            'software_updates',
            'admin:index',
        ]:
            self.assert_link(response, route, visible=False)
