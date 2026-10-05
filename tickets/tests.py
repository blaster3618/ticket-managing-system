from django.contrib.auth.models import Group
from django.test import TestCase
from accounts.models import Company, User

class TicketCreationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Acme")
        cls.customer = User.objects.create_user("customer", first_name="Alice", company=cls.company, must_change_password=False)
        cls.peer = User.objects.create_user("peer", first_name="Bob", company=cls.company, must_change_password=False)
        cls.staff = User.objects.create_user("staff", first_name="Sam", company=cls.company, must_change_password=False)
        cls.staff.groups.add(Group.objects.get_or_create(name="Support")[0])

    def setUp(self):
        self.client.force_login(self.customer)

    def form_data(self, **changes):
        from .models import Category, Component
        data = {"subject": "Cannot export report", "category": Category.objects.get(name="Technical issue").pk, "component": Component.objects.get(is_fallback=True).pk, "scenario": "Open reports, click Export", "expected_result": "A download", "actual_result": "Error 500", "issue_date": "", "requester_priority": "high"}
        data.update(changes)
        return data

    def test_new_ticket_page_has_structured_fields(self):
        response = self.client.get("/tickets/new/")
        self.assertEqual(response.status_code, 200)
        for field in ["Subject", "Scenario", "Expected result", "Actual result", "Issue date", "Priority", "Alice", "Acme"]:
            self.assertContains(response, field)

    def test_identity_time_and_priority_are_derived_or_validated(self):
        from .models import Ticket
        response = self.client.post("/tickets/new/", self.form_data(requester=self.peer.pk, requester_name_at_submission="Forged", company=self.peer.company_id, created_at="2000-01-01", staff_priority_override="low"))
        self.assertEqual(response.status_code, 302)
        ticket = Ticket.objects.get()
        self.assertEqual(ticket.requester, self.customer)
        self.assertEqual(ticket.created_by, self.customer)
        self.assertEqual(ticket.requester_name_at_submission, "Alice")
        self.assertEqual(ticket.company_name_at_submission, "Acme")
        self.assertGreater(ticket.created_at.year, 2000)
        self.assertIsNone(ticket.issue_date)
        self.assertIsNone(ticket.staff_priority_override)
        self.assertIsNone(ticket.owner)
        self.assertIsNone(ticket.first_response_at)
        self.assertEqual(ticket.status, "pending_support")
        self.assertEqual(ticket.events.get().kind, "created")
        self.assertRegex(ticket.reference, r"^TKT-\d{6,}$")

    def test_invalid_fields_keep_draft_and_create_nothing(self):
        from .models import Ticket
        for changes in [{"subject": " "}, {"scenario": " "}, {"subject": "x"*201}, {"scenario": "x"*10001}, {"expected_result": "x"*10001}, {"actual_result": "x"*10001}, {"issue_date": "not-date"}, {"component": ""}, {"category": ""}, {"requester_priority": "invalid"}]:
            with self.subTest(changes=list(changes)):
                response = self.client.post("/tickets/new/", self.form_data(**changes))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
                self.assertEqual(Ticket.objects.count(), 0)

    def test_optional_description_fields_and_unique_references(self):
        from .models import Ticket
        for _ in range(2):
            self.assertEqual(self.client.post("/tickets/new/", self.form_data(expected_result="", actual_result="", issue_date="2026-09-01")).status_code, 302)
        self.assertEqual(len(set(Ticket.objects.values_list("id", flat=True))), 2)

    def test_missing_company_or_name_blocks_submission(self):
        from .models import Ticket
        self.customer.company = None
        self.customer.save()
        response = self.client.post("/tickets/new/", self.form_data())
        self.assertContains(response, "administrator")
        self.assertEqual(Ticket.objects.count(), 0)
        self.customer.company = self.company
        self.customer.first_name = ""
        self.customer.save()
        self.assertContains(self.client.post("/tickets/new/", self.form_data()), "administrator")
        self.assertEqual(Ticket.objects.count(), 0)

    def test_requester_scope_includes_staff_created_cases_only_for_target(self):
        from .models import Ticket, Message
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post("/tickets/new/", self.form_data(requester=self.customer.pk)).status_code, 302)
        ticket = Ticket.objects.get()
        self.assertEqual(ticket.requester, self.customer)
        self.assertEqual(ticket.created_by, self.staff)
        self.assertIsNone(ticket.first_response_at)
        Message.objects.create(ticket=ticket, author=self.staff, body="Hidden investigation", visibility="internal")
        self.client.force_login(self.peer)
        self.assertEqual(self.client.get(f"/tickets/{ticket.pk}/").status_code, 404)
        self.assertContains(self.client.get("/?q=export"), "Cannot export report")
        self.assertNotContains(self.client.get("/?q=export"), f'href="/tickets/{ticket.pk}/"')
        self.client.force_login(self.customer)
        self.assertContains(self.client.get(f"/tickets/{ticket.pk}/"), "Cannot export report")
        self.assertNotContains(self.client.get(f"/tickets/{ticket.pk}/"), "Hidden investigation")
        self.assertNotContains(self.client.get("/?q=Hidden"), "Cannot export report")
        self.customer.first_name = "Changed"
        self.customer.save()
        ticket.refresh_from_db()
        self.assertEqual(ticket.requester_name_at_submission, "Alice")

    def test_support_selects_requester_before_identity_summary(self):
        self.client.force_login(self.staff)
        response = self.client.get(f"/tickets/new/?requester={self.peer.pk}")
        self.assertContains(response, "Bob")
        self.assertContains(response, "Acme")
        self.peer.is_active = False
        self.peer.save()
        response = self.client.post("/tickets/new/", self.form_data(requester=self.peer.pk))
        self.assertTrue(response.context["form"].errors)

    def test_component_settings_permissions_uniqueness_fallback_and_history(self):
        from .models import Component, Ticket, ConfigurationEvent
        self.assertEqual(self.client.get("/settings/components/").status_code, 403)
        self.assertEqual(self.client.post("/settings/components/", {"name":"Hack", "sort_order":0, "active":"on"}).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post("/settings/components/", {"name":"Reporting", "sort_order":5, "active":"on"}).status_code, 302)
        component = Component.objects.get(name="Reporting")
        self.assertEqual(ConfigurationEvent.objects.count(), 1)
        self.assertEqual(self.client.post("/settings/components/", {"name":"reporting", "sort_order":6, "active":"on"}).status_code, 200)
        self.client.post("/tickets/new/", self.form_data(requester=self.customer.pk, component=component.pk))
        self.assertEqual(self.client.post(f"/settings/components/{component.pk}/", {"name":"Custom Reports", "sort_order":2}).status_code, 302)
        component.refresh_from_db()
        self.assertFalse(component.active)
        self.assertEqual(Ticket.objects.get().component_id, component.pk)
        self.assertEqual(ConfigurationEvent.objects.count(), 2)
        fallback = Component.objects.get(is_fallback=True)
        response = self.client.post(f"/settings/components/{fallback.pk}/", {"name":fallback.name, "sort_order":0})
        self.assertEqual(response.status_code, 200)
        fallback.refresh_from_db()
        self.assertTrue(fallback.active)
        self.client.force_login(self.customer)
        response = self.client.post("/tickets/new/", self.form_data(component=component.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Open reports, click Export")
        self.assertEqual(Ticket.objects.count(), 1)

    def test_list_is_paginated_and_search_is_scoped(self):
        from .models import Ticket
        from .workflow import create_ticket
        from .models import Category, Component
        for i in range(27):
            create_ticket(self.customer, self.customer, f"Report {i}", Component.objects.first(), "Scenario", "", "", None, "normal")
        response = self.client.get("/")
        self.assertEqual(len(response.context["page_obj"]), 25)
        self.assertEqual(len(self.client.get("/?page=2").context["page_obj"]), 2)
        self.assertEqual(Ticket.objects.count(), 27)

    def test_editable_identity_is_a_ticket_snapshot_not_an_account_change(self):
        from .models import Ticket
        response = self.client.post("/tickets/new/", self.form_data(requester_name="On-site contact", company_name="Acme branch", requester=self.peer.pk), HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.status_code, 200)
        ticket = Ticket.objects.get()
        self.assertEqual(response.json()["redirect"], f"/tickets/{ticket.pk}/")
        self.assertEqual(ticket.requester_id, self.customer.pk)
        self.assertEqual(ticket.company_id, self.company.pk)
        self.assertEqual(ticket.requester_name_at_submission, "On-site contact")
        self.assertEqual(ticket.company_name_at_submission, "Acme branch")
        self.customer.refresh_from_db(); self.company.refresh_from_db()
        self.assertEqual(self.customer.first_name, "Alice"); self.assertEqual(self.company.name, "Acme")
        self.client.force_login(self.peer)
        self.assertEqual(self.client.get(f"/tickets/{ticket.pk}/").status_code, 404)
        self.client.force_login(self.customer)
        page = self.client.post("/tickets/new/", self.form_data(requester_name="Keep my edit", company_name="Keep company", subject=""))
        self.assertContains(page, 'value="Keep my edit"'); self.assertContains(page, 'value="Keep company"')
