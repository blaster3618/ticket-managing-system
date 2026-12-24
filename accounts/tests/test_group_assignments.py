from unittest.mock import patch

from django.contrib.auth.models import Group
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from tickets.models import Ticket
from tickets.queries import filtered_tickets
from ..group_assignments import CustomerGroupForm
from ..models import ActivityLog, Company, Entity, User


@override_settings(PORTAL_MAIL_ENABLED=False)
class CustomerGroupAssignmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Original customer group")
        cls.other_company = Company.objects.create(name="New customer group")
        cls.entity = Entity.objects.create(company=cls.company, name="Original office")
        cls.support_group = Group.objects.get_or_create(name="Support")[0]
        cls.admin = User.objects.create_superuser(
            "assignment-admin",
            email="admin@example.com",
            password="password",
            must_change_password=False,
        )
        cls.customer = User.objects.create_user(
            "assignment-customer",
            first_name="Original",
            last_name="Customer",
            email="customer@example.com",
            password="customer-password",
            company=cls.company,
            phone="0123456789",
            must_change_password=False,
        )
        cls.support = User.objects.create_user(
            "assignment-support",
            company=cls.company,
            must_change_password=False,
        )
        cls.support.groups.add(cls.support_group)
        cls.colleague = User.objects.create_user(
            "assignment-colleague",
            company=cls.company,
            must_change_password=False,
        )
        cls.new_colleague = User.objects.create_user(
            "assignment-new-colleague",
            company=cls.other_company,
            must_change_password=False,
        )
        cls.customer.allowed_companies.add(cls.company)

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse("customer_group_settings")

    def data(self, **overrides):
        return {"customer": self.customer.pk, "company": self.other_company.pk, **overrides}

    def account_updates(self):
        return ActivityLog.objects.filter(
            action="account_updated",
            target_type="account",
            target_id=str(self.customer.pk),
        )

    def post_after_validation(self, change, **overrides):
        validate = CustomerGroupForm.is_valid

        def validate_then_change(form):
            valid = validate(form)
            self.assertTrue(valid, form.errors)
            change()
            return valid

        with patch.object(CustomerGroupForm, "is_valid", validate_then_change):
            return self.client.post(self.url, self.data(**overrides))

    def test_admin_page_lists_customers_and_existing_groups(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["breadcrumb_current"], "Customer groups")
        self.assertTrue(response.context["breadcrumb_settings"])
        form = response.context["form"]
        self.assertEqual(set(form.fields), {"customer", "company"})
        self.assertEqual(
            set(form.fields["customer"].queryset),
            {self.customer, self.colleague, self.new_colleague},
        )
        self.assertEqual(set(form.fields["company"].queryset), {self.company, self.other_company})
        self.assertContains(response, f"Current group: {self.company.name}")
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

    def test_admin_changes_only_assigned_group_and_records_actor_and_before_after(self):
        before = User.objects.filter(pk=self.customer.pk).values().get()
        before_groups = set(self.customer.groups.all())
        before_grants = set(self.customer.allowed_companies.all())
        response = self.client.post(
            self.url,
            self.data(
                username="forged",
                email="forged@example.com",
                password="forged-password",
                role="admin",
                is_superuser="on",
                is_staff="on",
                is_active="",
                allowed_companies=[self.other_company.pk],
            ),
        )
        self.assertRedirects(response, self.url)
        self.customer.refresh_from_db()
        self.assertEqual(
            User.objects.filter(pk=self.customer.pk).values().get(),
            {**before, "company_id": self.other_company.pk},
        )
        self.assertEqual(set(self.customer.groups.all()), before_groups)
        self.assertEqual(set(self.customer.allowed_companies.all()), before_grants)
        event = self.account_updates().get()
        self.assertEqual(event.actor_id, self.admin.pk)
        self.assertEqual(event.outcome, "success")
        self.assertEqual(
            event.details,
            {
                "before": {"company_id": self.company.pk},
                "after": {"company_id": self.other_company.pk},
            },
        )

    def test_assignment_preserves_case_snapshots_and_own_history_but_switches_summaries(self):
        tickets = []
        for requester, company, entity in (
            (self.customer, self.company, self.entity),
            (self.colleague, self.company, self.entity),
            (self.new_colleague, self.other_company, None),
        ):
            tickets.append(
                Ticket.objects.create(
                    requester=requester,
                    created_by=requester,
                    company=company,
                    entity=entity or company.entities.get(is_parent=True),
                    requester_name_at_submission=requester.username,
                    company_name_at_submission=company.name,
                    entity_name_at_submission=entity.name if entity else company.name,
                    subject="Assignment history",
                    scenario="Issue",
                    requester_priority="normal",
                )
            )
        own, old_summary, new_summary = tickets
        before = list(Ticket.objects.order_by("pk").values())
        self.assertEqual(
            set(filtered_tickets(self.customer, {}, organisation_table=True)),
            {own, old_summary},
        )
        self.assertRedirects(self.client.post(self.url, self.data()), self.url)
        self.customer.refresh_from_db()
        self.assertEqual(list(Ticket.objects.order_by("pk").values()), before)
        self.assertEqual(
            set(filtered_tickets(self.customer, {}, organisation_table=True)),
            {own, new_summary},
        )
        self.assertQuerySetEqual(self.customer.support_companies(), [self.other_company])
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("ticket_detail", args=[own.pk])).status_code, 200)
        for ticket in (old_summary, new_summary):
            self.assertEqual(self.client.get(reverse("ticket_detail", args=[ticket.pk])).status_code, 404)

    def test_support_and_customer_cannot_view_or_post_assignment(self):
        for user in (self.support, self.customer):
            self.client.force_login(user)
            for method in (self.client.get, self.client.post):
                with self.subTest(user=user.username, method=method.__name__):
                    self.assertEqual(method(self.url, self.data()).status_code, 403)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.company.pk)
        self.assertFalse(self.account_updates().exists())

    def test_anonymous_and_inactive_admin_cannot_change_assignment(self):
        self.client.logout()
        for method in (self.client.get, self.client.post):
            self.assertEqual(method(self.url, self.data()).status_code, 302)
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        self.client.force_login(self.admin)
        for method in (self.client.get, self.client.post):
            self.assertEqual(method(self.url, self.data()).status_code, 302)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.company.pk)
        self.assertFalse(self.account_updates().exists())

    def test_missing_or_invalid_group_does_not_change_assignment(self):
        for value in (None, "", "bad", "1" * 40, 999999):
            data = self.data(company=value)
            if value is None:
                del data["company"]
            with self.subTest(company=value):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 200)
                self.assertIn("company", response.context["form"].errors)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.company.pk)
        self.assertFalse(self.account_updates().exists())

    def test_missing_invalid_support_and_admin_targets_are_rejected(self):
        for value in (None, "", "bad", "1" * 40, 999999, self.support.pk, self.admin.pk):
            data = self.data(customer=value)
            if value is None:
                del data["customer"]
            with self.subTest(customer=value):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 200)
                self.assertIn("customer", response.context["form"].errors)
        self.customer.refresh_from_db()
        self.support.refresh_from_db()
        self.admin.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.company.pk)
        self.assertEqual(self.support.company_id, self.company.pk)
        self.assertIsNone(self.admin.company_id)
        self.assertFalse(self.account_updates().exists())

    def test_target_role_is_rechecked_after_validation(self):
        for role in ("staff", "admin"):

            def change_role():
                if role == "staff":
                    self.customer.groups.add(self.support_group)
                else:
                    User.objects.filter(pk=self.customer.pk).update(is_superuser=True)

            with self.subTest(role=role):
                response = self.post_after_validation(change_role)
                self.assertEqual(response.status_code, 200)
                self.assertIn("customer", response.context["form"].errors)
                self.customer.refresh_from_db()
                self.assertEqual(self.customer.company_id, self.company.pk)
            self.customer.groups.clear()
            User.objects.filter(pk=self.customer.pk).update(is_superuser=False)
        self.assertFalse(self.account_updates().exists())

    def test_actor_role_and_active_status_are_rechecked_after_validation(self):
        for field in ("is_superuser", "is_active"):
            with self.subTest(field=field):
                response = self.post_after_validation(
                    lambda: User.objects.filter(pk=self.admin.pk).update(**{field: False}),
                )
                self.assertEqual(response.status_code, 403)
                self.customer.refresh_from_db()
                self.assertEqual(self.customer.company_id, self.company.pk)
            User.objects.filter(pk=self.admin.pk).update(**{field: True})
        self.assertFalse(self.account_updates().exists())

    def test_archived_groups_cannot_be_assigned_even_after_validation(self):
        response = self.post_after_validation(
            lambda: Company.objects.filter(pk=self.other_company.pk).update(archived=True),
        )
        self.assertContains(response, "This group is no longer available.")
        self.assertNotIn(self.other_company, CustomerGroupForm().fields["company"].queryset)
        self.assertEqual(self.client.post(self.url, self.data()).status_code, 200)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.company.pk)
        self.assertFalse(self.account_updates().exists())

    def test_csrf_is_required_and_valid_token_allows_assignment(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.url, self.data()).status_code, 403)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.company.pk)
        self.assertFalse(self.account_updates().exists())
        self.assertEqual(client.get(self.url).status_code, 200)
        token = client.cookies["csrftoken"].value
        self.assertRedirects(client.post(self.url, self.data(csrfmiddlewaretoken=token)), self.url)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.other_company.pk)
