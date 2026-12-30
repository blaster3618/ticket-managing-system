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

    def test_admin_sees_grouped_configuration_and_audit_links(self):
        response = self.settings_for(admin=True)
        self.assertContains(response, 'Default portal logo')
        for heading in ['Personal', 'System configuration', 'Communications', 'Audit &amp; reports', 'Administration']:
            self.assertContains(response, f'>{heading}</h2>')
        for route in [
            'profile_settings',
            'password_change',
            'category_settings',
            'component_settings',
            'session_policy_settings',
            'case_policy_settings',
            'upload_policy_settings',
            'email_settings',
            'activity_log',
            'reports',
            'customer_group_settings',
            'portal_logo_settings',
            'database_settings',
            'admin:index',
        ]:
            self.assert_link(response, route)

    def test_support_sees_case_configuration_without_admin_or_export_links(self):
        response = self.settings_for(support=True)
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
        self.assert_link(response, 'profile_settings')
        self.assert_link(response, 'password_change')
        for heading in ['System configuration', 'Communications', 'Audit &amp; reports', 'Administration']:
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
            'admin:index',
        ]:
            self.assert_link(response, route, visible=False)
