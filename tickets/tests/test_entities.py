import csv
from io import StringIO

from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse

from accounts.models import Company, Entity, User
from ..forms import TicketForm
from ..models import Category, Component, Ticket
from ..queries import filtered_tickets
from ..workflow import create_ticket


class CaseEntityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Primary company")
        cls.other_company = Company.objects.create(name="Second company")
        cls.unassigned = Company.objects.create(name="Unassigned company")
        cls.company_only = Company.objects.create(name="Company without entities")
        cls.customer = User.objects.create_user(
            "entity-customer", first_name="Customer", company=cls.company, must_change_password=False
        )
        cls.colleague = User.objects.create_user(
            "entity-colleague", first_name="Colleague", company=cls.company, must_change_password=False
        )
        cls.foreign_customer = User.objects.create_user(
            "foreign-customer", first_name="Foreign", company=cls.unassigned, must_change_password=False
        )
        cls.support = User.objects.create_user("entity-support", is_superuser=True, must_change_password=False)
        cls.staff = User.objects.create_user("entity-staff", must_change_password=False)
        cls.staff.groups.add(Group.objects.get_or_create(name="Support")[0])
        cls.a = Entity.objects.create(name="Trading", company=cls.company)
        cls.b = Entity.objects.create(name="Manufacturing", company=cls.company)
        cls.foreign = Entity.objects.create(name="Second company office", company=cls.other_company)
        cls.customer.allowed_companies.add(cls.other_company, cls.company_only)
        cls.component = Component.objects.filter(active=True).first()
        cls.category = Category.objects.filter(active=True).first()

    def create(self, *, requester=None, actor=None, **kwargs):
        requester = requester or self.customer
        return create_ticket(
            actor or requester,
            requester,
            "Entity support request",
            self.component,
            "Problem",
            "",
            "",
            None,
            "normal",
            **kwargs,
        )

    def data(self, **extra):
        return {
            "subject": "Entity support request",
            "component": self.component.pk,
            "category": self.category.pk,
            "scenario": "Problem",
            "requester_priority": "normal",
            **extra,
        }

    def test_customer_uses_profile_group_and_staff_can_choose_any_group(self):
        primary = self.create(entity=self.b)
        self.assertEqual(primary.company, self.company)
        with self.assertRaises(ValidationError):
            self.create(company=self.other_company, entity=self.foreign)
        for actor in (self.staff, self.support):
            ticket = self.create(actor=actor, company=self.other_company, entity=self.foreign)
            self.assertEqual((ticket.company, ticket.entity), (self.other_company, self.foreign))
            self.assertEqual(ticket.company_name_at_submission, self.other_company.name)
            self.assertEqual(ticket.entity_name, self.foreign.name)
            self.assertEqual(ticket.events.get(kind="created").after["company_id"], self.other_company.pk)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company, self.company)

    def test_customer_form_ignores_legacy_grants_and_includes_active_companies(self):
        self.b.active = False
        self.b.save()
        form = TicketForm(actor=self.customer)
        self.assertEqual(set(form.fields["entity"].queryset), {self.a, self.company.entities.get(is_parent=True)})
        self.assertEqual(set(form.fields["company"].queryset), {self.company})
        self.assertIsNone(form.fields["entity"].empty_label)
        self.assertEqual(self.create(entity=self.a).entity, self.a)

    def test_workflow_rejects_foreign_groups_and_mismatched_or_inactive_companies(self):
        self.b.active = False
        self.b.save()
        for actor in (self.customer, self.staff, self.support):
            for values in (
                {"company": self.company, "entity": self.foreign},
                {"company": self.company, "entity": self.b},
                {"company": Company(pk=999999)},
                {"entity": Entity(pk=999999)},
            ):
                with self.subTest(values=values, actor=actor.pk), self.assertRaises(ValidationError):
                    self.create(actor=actor, **values)
        for group in (self.other_company, self.unassigned, self.company_only):
            with self.subTest(group=group.pk), self.assertRaises(ValidationError):
                self.create(company=group)
        with self.assertRaises(PermissionDenied):
            self.create(actor=self.colleague)
        self.assertFalse(Ticket.objects.exists())

    def test_single_company_does_not_replace_the_group_self_choice(self):
        form = TicketForm(self.data(requester=self.customer.pk, company=self.other_company.pk), actor=self.staff)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data["entity"])
        self.assertIsNone(form.fields["entity"].empty_label)
        ticket = self.create(actor=self.staff, company=self.other_company)
        self.assertTrue(ticket.entity.is_parent)
        self.assertEqual(ticket.entity_name_at_submission, self.other_company.name)

    def test_all_inactive_companies_still_allow_group_self_cases(self):
        self.company.entities.filter(is_parent=False).update(active=False)
        form = TicketForm(self.data(company=self.company.pk), actor=self.customer)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.fields["entity"].queryset.get().is_parent)
        ticket = self.create()
        self.assertTrue(ticket.entity.is_parent)
        self.assertEqual(ticket.entity_name, self.company.name)

    def test_group_without_companies_allows_group_self_creation(self):
        form = TicketForm(self.data(requester=self.customer.pk, company=self.company_only.pk), actor=self.staff)
        self.assertTrue(form.is_valid(), form.errors)
        ticket = self.create(actor=self.staff, company=self.company_only)
        self.assertTrue(ticket.entity.is_parent)
        self.assertEqual(ticket.entity_name, self.company_only.name)

    def test_post_validates_group_and_company_for_customer_staff_and_admin(self):
        self.b.active = False
        self.b.save()
        for actor in (self.customer, self.staff, self.support):
            self.client.force_login(actor)
            group, entity = (self.company, self.a) if actor == self.customer else (self.other_company, self.foreign)
            data = self.data(requester=self.customer.pk, company=group.pk, entity=entity.pk)
            response = self.client.post(reverse("ticket_create"), data)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(Ticket.objects.latest("pk").company_id, group.pk)
            mismatched = self.foreign if actor == self.customer else self.a
            invalid_values = [
                {"entity": mismatched.pk},
                {"entity": "bad"},
                {"company": self.company.pk, "entity": self.b.pk},
            ]
            if actor != self.customer:
                invalid_values += [{"company": ""}, {"company": "bad"}, {"company": "1" * 40}]
            for invalid in invalid_values:
                with self.subTest(actor=actor.pk, invalid=invalid):
                    response = self.client.post(reverse("ticket_create"), {**data, **invalid})
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.context["form"].errors)
        self.client.force_login(self.customer)
        response = self.client.post(
            reverse("ticket_create"), self.data(company=self.other_company.pk, entity=self.foreign.pk)
        )
        self.assertIn("entity", response.context["form"].errors)
        self.assertEqual(Ticket.objects.count(), 3)

    def test_customer_group_is_fixed_even_when_posted_value_is_missing_or_forged(self):
        self.client.force_login(self.customer)
        for group in (None, "", "bad", "1" * 40, self.other_company.pk):
            data = self.data(entity=self.a.pk)
            if group is not None:
                data["company"] = group
            with self.subTest(group=group):
                response = self.client.post(reverse("ticket_create"), data)
                self.assertEqual(response.status_code, 302)
                ticket = Ticket.objects.latest("pk")
                self.assertEqual((ticket.company_id, ticket.entity_id), (self.company.pk, self.a.pk))
                self.assertEqual(ticket.company_name_at_submission, "Primary company")
                self.assertEqual(ticket.entity_name_at_submission, "Trading")

    def test_customer_without_assigned_group_cannot_create_a_case(self):
        self.customer.company = None
        self.customer.save(update_fields=["company"])
        self.client.force_login(self.customer)
        response = self.client.get(reverse("ticket_create"))
        form = response.context["form"]
        self.assertTrue(form.fields["company"].disabled)
        self.assertIsNone(form.initial["company"])
        self.assertFalse(form.fields["entity"].queryset.exists())
        for values in ({}, {"company": self.company.pk, "entity": self.a.pk}):
            with self.subTest(values=values):
                response = self.client.post(reverse("ticket_create"), self.data(**values))
                self.assertEqual(response.status_code, 200)
                self.assertIn("company", response.context["form"].errors)
        with self.assertRaises(ValidationError):
            self.create(actor=self.staff, company=self.company, entity=self.a)
        self.assertFalse(Ticket.objects.exists())

    def test_profile_group_change_after_form_validation_is_rechecked(self):
        form = TicketForm(self.data(company=self.company.pk, entity=self.a.pk), actor=self.customer)
        self.assertTrue(form.is_valid(), form.errors)
        User.objects.filter(pk=self.customer.pk).update(company=self.other_company)
        with self.assertRaises(ValidationError):
            create_ticket(actor=self.customer, requester=self.customer, **form.cleaned_data)
        self.assertFalse(Ticket.objects.exists())

    def test_company_deactivation_after_form_validation_is_rechecked(self):
        form = TicketForm(self.data(company=self.company.pk, entity=self.a.pk), actor=self.customer)
        self.assertTrue(form.is_valid(), form.errors)
        Entity.objects.filter(pk=self.a.pk).update(active=False)
        with self.assertRaises(ValidationError):
            create_ticket(actor=self.customer, requester=self.customer, **form.cleaned_data)
        self.assertFalse(Ticket.objects.exists())

    def test_staff_role_revocation_after_form_validation_is_rechecked(self):
        form = TicketForm(
            self.data(requester=self.customer.pk, company=self.other_company.pk, entity=self.foreign.pk),
            actor=self.staff,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.staff.groups.clear()
        with self.assertRaises(PermissionDenied):
            create_ticket(actor=self.staff, **form.cleaned_data)
        self.assertFalse(Ticket.objects.exists())

    def test_staff_requester_change_allows_other_groups_but_validates_customer(self):
        form = TicketForm(
            self.data(requester=self.colleague.pk, company=self.other_company.pk, entity=self.foreign.pk),
            actor=self.staff,
        )
        self.assertTrue(form.is_valid(), form.errors)
        for invalid in ("x", "1" * 40, self.staff.pk, self.support.pk):
            form = TicketForm(self.data(requester=invalid, company=self.company.pk, entity=self.a.pk), actor=self.staff)
            self.assertFalse(form.is_valid())
            self.assertIn("requester", form.errors)

    def test_archived_group_keeps_history_but_rejects_new_cases_even_from_stale_forms(self):
        ticket = self.create(entity=self.a)
        data = self.data(requester=self.customer.pk, company=self.company.pk, entity=self.a.pk)
        stale = TicketForm(data, actor=self.staff)
        self.assertTrue(stale.is_valid(), stale.errors)
        Company.objects.filter(pk=self.company.pk).update(archived=True)
        with self.assertRaises(ValidationError):
            create_ticket(actor=self.staff, **stale.cleaned_data)
        with self.assertRaises(ValidationError):
            self.create()
        for actor in (self.customer, self.staff, self.support):
            self.client.force_login(actor)
            response = self.client.get(reverse("ticket_create"), {"requester": self.customer.pk})
            options = response.context["requester_details"][str(self.customer.pk)]["companies"]
            self.assertIsNone(response.context["requester_details"][str(self.customer.pk)]["company_id"])
            self.assertNotIn(self.company.pk, [item["id"] for item in options])
            self.assertNotIn(self.company, response.context["form"].fields["company"].queryset)
            self.assertEqual(self.client.post(reverse("ticket_create"), data).status_code, 200)
        self.assertEqual(Ticket.objects.count(), 1)
        self.assertIn(ticket, filtered_tickets(self.customer, {}))
        self.assertIn(ticket, filtered_tickets(self.colleague, {}, organisation_table=True))
        self.assertEqual(self.create(actor=self.staff, company=self.other_company).company_id, self.other_company.pk)

    def test_customer_payload_is_profile_scoped_and_staff_payload_includes_all_groups(self):
        self.b.active = False
        self.b.save()
        for actor in (self.customer, self.staff, self.support):
            self.client.force_login(actor)
            response = self.client.get(reverse("ticket_create"), {"requester": self.customer.pk})
            details = response.context["requester_details"][str(self.customer.pk)]
            expected = (
                {self.company.pk} if actor == self.customer else set(Company.objects.values_list("pk", flat=True))
            )
            self.assertEqual({item["id"] for item in details["companies"]}, expected)
            self.assertEqual(
                set(response.context["form"].fields["company"].queryset.values_list("pk", flat=True)), expected
            )
            primary = next(item for item in details["companies"] if item["id"] == self.company.pk)
            self.assertEqual(
                {item["id"] for item in primary["entities"]}, {self.a.pk, self.company.entities.get(is_parent=True).pk}
            )
            self.assertContains(response, 'id="id_company"')
            self.assertNotContains(response, 'id="id_company_name"')
            form = response.context["form"]
            self.assertEqual(form.initial["company"], self.company)
            self.assertEqual(form.fields["company"].disabled, actor == self.customer)
            self.assertFalse(form.fields["entity"].disabled)
            self.assertEqual('disabled' in str(form["company"]), actor == self.customer)
            if actor == self.customer:
                self.assertEqual(set(response.context["requester_details"]), {str(self.customer.pk)})

    def test_snapshot_and_own_history_survive_company_rename_and_profile_group_change(self):
        ticket = self.create(entity=self.a)
        original = ticket.entity_name
        self.company.name = "Renamed group"
        self.company.save(update_fields=["name"])
        self.a.name, self.a.active = "Renamed", False
        self.a.save()
        self.customer.company = self.other_company
        self.customer.save(update_fields=["company"])
        ticket.refresh_from_db()
        self.assertEqual((ticket.company_id, ticket.entity_id), (self.company.pk, self.a.pk))
        self.assertEqual(ticket.company_name_at_submission, "Primary company")
        self.assertEqual(ticket.entity_name_at_submission, "Trading")
        self.assertEqual(ticket.entity_name, original)
        created = ticket.events.get(kind="created").after
        self.assertEqual((created["company_id"], created["entity_id"]), (self.company.pk, self.a.pk))
        with self.assertRaises(ProtectedError):
            self.a.delete()
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("ticket_detail", args=[ticket.pk])).status_code, 200)
        self.assertIn(ticket, filtered_tickets(self.customer, {}, organisation_table=True))

    def test_group_summaries_do_not_grant_conversation_access_or_honor_legacy_grants(self):
        allowed = self.create(requester=self.colleague, entity=self.a)
        hidden = self.create(requester=self.foreign_customer)
        own = self.create(actor=self.staff, company=self.other_company, entity=self.foreign)
        foreign = self.create(
            actor=self.staff, requester=self.colleague, company=self.other_company, entity=self.foreign
        )
        self.assertEqual(set(filtered_tickets(self.customer, {}, organisation_table=True)), {allowed, own})
        self.client.force_login(self.customer)
        for ticket in (allowed, hidden, foreign):
            self.assertEqual(self.client.get(reverse("ticket_detail", args=[ticket.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("ticket_detail", args=[own.pk])).status_code, 200)
        self.assertNotIn(foreign, filtered_tickets(self.customer, {}, organisation_table=True))
        self.customer.allowed_companies.clear()
        self.assertEqual(set(filtered_tickets(self.customer, {}, organisation_table=True)), {allowed, own})

    def test_customer_company_filter_and_table_show_case_company(self):
        primary = self.create(entity=self.a)
        secondary = self.create(actor=self.staff, company=self.other_company, entity=self.foreign)
        self.assertEqual(list(filtered_tickets(self.customer, {"company": str(self.other_company.pk)})), [secondary])
        self.assertEqual(list(filtered_tickets(self.customer, {"entity": str(self.a.pk)})), [primary])
        self.assertFalse(filtered_tickets(self.customer, {"company": "invalid"}).exists())
        self.client.force_login(self.customer)
        response = self.client.get(reverse("home"), {"company": self.other_company.pk, "sort": "company"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-label="Group"')
        self.assertContains(response, 'data-label="Company"')
        self.assertContains(response, self.other_company.name)
        self.assertNotContains(response, self.unassigned.name)

    def test_posted_free_text_group_cannot_override_selected_group(self):
        self.client.force_login(self.customer)
        response = self.client.post(
            reverse("ticket_create"),
            self.data(company=self.company.pk, entity=self.a.pk, company_name="Forged group label"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Ticket.objects.latest("pk").company_name_at_submission, self.company.name)

    def test_conversation_export_keeps_selected_company_and_entity(self):
        ticket = self.create(actor=self.staff, company=self.other_company, entity=self.foreign)
        self.client.force_login(self.support)
        response = self.client.get(reverse("conversation_export", args=[ticket.pk]), {"format": "json"})
        self.assertEqual(response.json()["case"]["entity_name"], self.foreign.name)
        self.assertEqual(response.json()["case"]["entity_id"], self.foreign.pk)

    def test_group_self_snapshot_survives_rename_and_keeps_raw_export_keys(self):
        ticket = self.create()
        original_name = self.company.name
        self.create(entity=self.a)
        self.company.name = "Renamed group"
        self.company.save(update_fields=["name"])
        ticket.refresh_from_db()
        self.assertEqual(ticket.company_id, self.company.pk)
        self.assertEqual(ticket.company_name_at_submission, original_name)
        self.assertTrue(ticket.entity.is_parent)
        self.assertEqual(ticket.entity_name_at_submission, original_name)
        self.assertEqual(ticket.entity_name, original_name)
        self.assertEqual(list(filtered_tickets(self.customer, {"entity": f"group:{self.company.pk}"})), [ticket])
        for invalid in ("group:", "group:invalid", "group:" + "1" * 40):
            self.assertFalse(filtered_tickets(self.customer, {"entity": invalid}).exists())
        self.client.force_login(self.support)
        response = self.client.get(reverse("report_download", args=["tickets"]), {"entity": f"group:{self.company.pk}"})
        rows = list(csv.DictReader(StringIO(b"".join(response.streaming_content).decode("utf-8-sig"))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["company_id"], str(self.company.pk))
        self.assertEqual(rows[0]["entity_id"], str(ticket.entity_id))
        self.assertEqual(rows[0]["entity_name_at_submission"], original_name)
        self.assertEqual(rows[0]["schema_version"], "7")
