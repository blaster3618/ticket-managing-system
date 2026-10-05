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
        self.assertEqual(self.client.post("/accounts/login/", {"username":"customer", "password":"Initial-Test-4927!"}).status_code, 302)
        self.assertRedirects(self.client.get("/"), "/accounts/password-change/", fetch_redirect_response=False)
        response = self.client.post("/accounts/password-change/", {"old_password": "Initial-Test-4927!", "new_password1": "A-New-Secret-93728!", "new_password2": "A-New-Secret-93728!"})
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertContains(self.client.get("/"), "Organisation tickets")

    def test_support_shell_and_no_account_administration(self):
        self.client.force_login(self.support)
        self.assertContains(self.client.get("/"), "Support queue")
        self.assertEqual(self.client.get("/admin/").status_code, 302)

    def test_disabled_user_cannot_login_or_keep_session(self):
        self.client.force_login(self.support)
        self.support.is_active = False
        self.support.save()
        self.assertEqual(self.client.post("/accounts/login/", {"username":"support", "password":"Initial-Test-4927!"}).status_code, 200)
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


class CompanyDeletionTests(TestCase):
    def test_admin_deletes_company_without_deleting_accounts_or_cases(self):
        from django.core.exceptions import ValidationError
        from tickets.test_workflow import WorkflowFixture
        from tickets.workflow import create_ticket
        fixture = WorkflowFixture()
        fixture.make_fixture()
        admin_user = get_user_model().objects.create_superuser("company-admin", password="unused", must_change_password=False)
        self.client.force_login(admin_user)
        url = f"/admin/accounts/company/{fixture.company.pk}/delete/"
        confirmation = self.client.get(url)
        self.assertEqual(confirmation.status_code, 200)
        self.assertFalse(confirmation.context["perms_lacking"])
        self.assertFalse(confirmation.context["protected"])
        response = self.client.post(url, {"post":"yes"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Company.objects.filter(pk=fixture.company.pk).exists())
        fixture.customer.refresh_from_db()
        fixture.ticket.refresh_from_db()
        self.assertIsNone(fixture.customer.company_id)
        self.assertTrue(fixture.customer.is_active)
        self.assertIsNone(fixture.ticket.company_id)
        self.assertEqual(fixture.ticket.company_name_at_submission, "Workflow company")
        self.assertEqual(fixture.ticket.requester_id, fixture.customer.pk)
        self.assertTrue(fixture.ticket.events.exists())
        self.assertTrue(get_user_model().objects.filter(pk=fixture.staff_a.pk).exists())
        with self.assertRaises(ValidationError):
            create_ticket(fixture.customer, fixture.customer, "New case", fixture.component, "Scenario", "", "", None, "normal")
        self.client.force_login(fixture.staff_a)
        self.assertEqual(self.client.post(f"/admin/accounts/user/{fixture.customer.pk}/delete/", {"post":"yes"}).status_code, 302)


class UserDeletionTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("deletion-admin", password="unused", must_change_password=False)
        self.client.force_login(self.admin)

    def test_unused_account_can_be_deleted_individually_and_in_bulk(self):
        for bulk in [False, True]:
            user = get_user_model().objects.create_user(f"unused-{bulk}")
            if bulk:
                response = self.client.post("/admin/accounts/user/", {"action":"delete_selected", "_selected_action":[user.pk], "post":"yes"})
            else:
                url = f"/admin/accounts/user/{user.pk}/delete/"
                self.assertFalse(self.client.get(url).context["perms_lacking"])
                response = self.client.post(url, {"post":"yes"})
            self.assertEqual(response.status_code, 302)
            self.assertFalse(get_user_model().objects.filter(pk=user.pk).exists())

    def test_account_with_ticket_history_is_preserved_with_guidance(self):
        from tickets.test_workflow import WorkflowFixture
        fixture = WorkflowFixture(); fixture.make_fixture()
        url = f"/admin/accounts/user/{fixture.customer.pk}/delete/"
        response = self.client.post(url, {"post":"yes"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Clear Active")
        self.assertFalse(response.context["perms_lacking"])
        self.assertTrue(response.context["protected"])
        self.assertTrue(get_user_model().objects.filter(pk=fixture.customer.pk).exists())
        fixture.ticket.refresh_from_db()
        self.assertEqual(fixture.ticket.requester_id, fixture.customer.pk)

    def test_admin_cannot_delete_own_account_including_bulk(self):
        self.assertEqual(self.client.post(f"/admin/accounts/user/{self.admin.pk}/delete/", {"post":"yes"}).status_code, 403)
        selection = {"action":"delete_selected", "_selected_action":[self.admin.pk]}
        response = self.client.post("/admin/accounts/user/", selection)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "your signed-in account")
        self.assertEqual(self.client.post("/admin/accounts/user/", {**selection, "post":"yes"}).status_code, 403)
        self.assertTrue(get_user_model().objects.filter(pk=self.admin.pk).exists())


class ProfileSettingsTests(TestCase):
    def setUp(self):
        from tickets.test_workflow import WorkflowFixture
        fixture = WorkflowFixture(); fixture.make_fixture()
        self.user, self.ticket, self.other = fixture.customer, fixture.ticket, fixture.staff_a
        self.client.force_login(self.user)

    def test_profile_updates_only_own_allowed_fields_and_keeps_ticket_snapshot(self):
        old_name = self.ticket.requester_name_at_submission
        response = self.client.post("/settings/profile/", {"first_name":"Updated", "last_name":"Name", "email":"new@example.com", "phone":"+60 12 3456789", "position":"Analyst", "department":"Finance", "time_zone":"Asia/Tokyo", "font_family":"georgia", "font_size":"20", "is_superuser":"1", "is_staff":"1", "role":"admin", "username":"forged", "company":"", "id":self.other.pk})
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db(); self.other.refresh_from_db(); self.ticket.refresh_from_db()
        self.assertEqual(self.user.get_full_name(), "Updated Name")
        self.assertEqual(self.user.time_zone, "Asia/Tokyo")
        self.assertEqual(self.user.phone, "+60 12 3456789")
        self.assertEqual(self.user.font_size, 20)
        self.assertContains(self.client.get("/"), 'data-text-size="20"')
        self.assertEqual(self.user.font_family, "georgia")
        self.assertContains(self.client.get("/"), 'data-font="georgia"')
        self.assertEqual(self.user.position, "Analyst")
        self.assertEqual(self.user.department, "Finance")
        self.assertFalse(self.user.is_superuser)
        self.assertFalse(self.user.is_staff)
        self.assertEqual(self.user.username, "requester")
        self.assertIsNotNone(self.user.company_id)
        self.assertEqual(self.other.first_name, "Staff A")
        self.assertEqual(self.ticket.requester_name_at_submission, old_name)

    def test_invalid_timezone_keeps_profile_and_valid_timezone_changes_display(self):
        from datetime import datetime, timezone
        self.assertEqual(self.user.time_zone, "Asia/Kuala_Lumpur")
        response = self.client.post("/settings/profile/", {"first_name":"Forged", "time_zone":"Unknown/Zone"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("time_zone", response.context["form"].errors)
        self.user.refresh_from_db(); self.assertEqual(self.user.first_name, "Requester")
        self.ticket.public_updated_at = datetime(2026,9,1,tzinfo=timezone.utc)
        self.ticket.save()
        self.assertContains(self.client.get("/"), "01 Sep 2026, 08:00")
        self.user.time_zone = "Asia/Tokyo"; self.user.save()
        self.assertContains(self.client.get("/"), "01 Sep 2026, 09:00")
        self.client.force_login(self.other)
        self.assertContains(self.client.get("/"), "01 Sep 2026, 08:00")
        self.client.logout()
        self.assertEqual(self.client.get("/settings/profile/").status_code, 302)

    def test_font_choices_are_validated_without_changing_other_accounts(self):
        response = self.client.post("/settings/profile/", {"first_name":"Wrong", "time_zone":"Asia/Kuala_Lumpur", "font_family":"url(evil)"})
        self.assertIn("font_family", response.context["form"].errors)
        self.user.refresh_from_db(); self.other.refresh_from_db()
        self.assertEqual(self.user.first_name, "Requester")
        self.assertEqual(self.other.font_family, "system")

    def test_text_size_only_accepts_supported_sizes(self):
        for size in ["0", "15", "999", "large"]:
            response = self.client.post("/settings/profile/", {"first_name":"Wrong", "time_zone":"Asia/Kuala_Lumpur", "font_size":size})
            self.assertIn("font_size", response.context["form"].errors)
        self.user.refresh_from_db()
        self.assertEqual(self.user.font_size, 16)
        self.assertEqual(self.user.first_name, "Requester")

    def test_timezone_menu_is_curated_and_preserves_only_own_saved_exception(self):
        from zoneinfo import ZoneInfo
        from .forms import ProfileForm, COMMON_TIME_ZONES
        zones = {value for _, cities in COMMON_TIME_ZONES for value, _ in cities}
        self.assertLess(len(zones), 50)
        for zone in zones:
            ZoneInfo(zone)
        self.assertIn("Asia/Kuala_Lumpur", zones)
        self.assertNotIn("Asia/Kuching", zones)
        self.user.time_zone = "Asia/Kuching"
        form = ProfileForm(instance=self.user)
        self.assertIn("Asia/Kuching", {value for _, cities in form.fields["time_zone"].choices for value, _ in cities})
        other = ProfileForm(instance=self.other)
        self.assertNotIn("Asia/Kuching", {value for _, cities in other.fields["time_zone"].choices for value, _ in cities})
        self.assertEqual(other.initial["time_zone"], "Asia/Kuala_Lumpur")
