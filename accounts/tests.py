from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from .models import Company

class AccountAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Example company")
        cls.user = get_user_model().objects.create_user("customer", password="Initial-Test-4927!", first_name="Alex", company=cls.company)
        cls.support = get_user_model().objects.create_user("support", password="Initial-Test-4927!", first_name="Sam", company=cls.company, must_change_password=False)
        cls.support.groups.add(Group.objects.get_or_create(name="Support")[0])

    def test_anonymous_requires_login(self):
        self.assertRedirects(self.client.get("/"), "/accounts/login/?next=/", fetch_redirect_response=False)

    def test_initial_password_change_is_enforced_and_cleared(self):
        self.assertTrue(self.client.login(username="customer", password="Initial-Test-4927!"))
        self.assertRedirects(self.client.get("/"), "/accounts/password-change/", fetch_redirect_response=False)
        response = self.client.post("/accounts/password-change/", {"old_password": "Initial-Test-4927!", "new_password1": "A-New-Secret-93728!", "new_password2": "A-New-Secret-93728!"})
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertContains(self.client.get("/"), "My tickets")

    def test_support_shell_and_no_account_administration(self):
        self.client.force_login(self.support)
        self.assertContains(self.client.get("/"), "Support queue")
        self.assertEqual(self.client.get("/admin/").status_code, 302)

    def test_disabled_user_cannot_login_or_keep_session(self):
        self.client.force_login(self.support)
        self.support.is_active = False
        self.support.save()
        self.assertFalse(self.client.login(username="support", password="Initial-Test-4927!"))
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_requester_cannot_use_support_or_admin(self):
        self.user.must_change_password = False
        self.user.save()
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/support/").status_code, 403)
        self.assertEqual(self.client.get("/admin/").status_code, 302)

    def test_is_staff_flag_does_not_grant_account_admin(self):
        self.support.is_staff = True
        self.support.user_permissions.set([])
        self.support.save()
        self.client.force_login(self.support)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
