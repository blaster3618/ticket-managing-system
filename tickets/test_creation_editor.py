import csv
import io
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.test import TestCase
from accounts.models import User
from .models import Ticket
from .test_workflow import WorkflowFixture
from .workflow import create_ticket
from .rich_text import clean_description
from .templatetags.issue_text import issue_description


class CreationEditorTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()
        self.client.force_login(self.staff_a)
        self.data = {"requester": self.customer.pk, "subject": "Formatted case", "category": self.category.pk,
                     "component": self.component.pk, "scenario": "A scenario", "requester_priority": "normal"}

    def test_only_active_customers_can_be_selected_or_submitted(self):
        admin = User.objects.create_superuser("editor-admin", password="unused", first_name="Admin", company=self.company)
        inactive = User.objects.create_user("inactive", first_name="Inactive", company=self.company, is_active=False)
        page = self.client.get("/tickets/new/")
        self.assertEqual(list(page.context["form"].fields["requester"].queryset), [self.customer])
        self.assertNotContains(page, "Load requester")
        self.assertEqual(page.context["selected_requester"], self.customer)
        for rejected in [self.staff_a, self.staff_b, admin, inactive]:
            response = self.client.post("/tickets/new/", {**self.data, "requester": rejected.pk})
            self.assertIn("requester", response.context["form"].errors)
            with self.assertRaises(ValidationError):
                create_ticket(self.staff_a, rejected, "Rejected", self.component, "Scenario", "", "", None, "normal")
        self.assertEqual(Ticket.objects.count(), 1)
        self.customer.is_active = False; self.customer.save()
        page = self.client.get("/tickets/new/")
        self.assertIsNone(page.context["selected_requester"])
        self.assertEqual(page.context["requester_details"], {})

    def test_formatting_survives_validation_save_and_both_role_views_with_plain_exports(self):
        html = '<p><strong>Bold</strong> <em>Italic</em> <u>Underline</u></p><ul><li>First</li></ul><ol><li>Next</li></ol>'
        payload = {**self.data, "issue_format": "html", "scenario": html, "expected_result": "<p>Expected</p>", "actual_result": "<p>Actual</p>"}
        bad = self.client.post("/tickets/new/", {**payload, "issue_date": "bad"})
        self.assertEqual(bad.context["form"]["scenario"].value(), html)
        self.assertEqual(bad.context["form"]["issue_format"].value(), "html")
        self.assertEqual(self.client.post("/tickets/new/", payload).status_code, 302)
        ticket = Ticket.objects.latest("pk")
        self.assertEqual(ticket.issue_format, "html")
        self.assertEqual(ticket.scenario, html)
        for actor in [self.customer, self.staff_a]:
            self.client.force_login(actor)
            page = self.client.get(f"/tickets/{ticket.pk}/")
            self.assertContains(page, html)
            self.assertContains(page, "<p>Expected</p>")
        self.staff_a.user_permissions.add(Permission.objects.get(codename="export_reports"))
        response = self.client.get("/reports/tickets.csv")
        rows = list(csv.DictReader(io.StringIO(b"".join(response.streaming_content).decode("utf-8-sig"))))
        row = next(row for row in rows if row["id"] == str(ticket.pk))
        self.assertIn("Bold Italic Underline", row["scenario"])
        self.assertNotIn("<", row["scenario"])

    def test_empty_or_unsafe_formatting_cannot_bypass_validation_or_execute(self):
        for value in ["<p><br></p>", "<u>&nbsp;</u>", "<img src=x onerror=alert(1)>"]:
            response = self.client.post("/tickets/new/", {**self.data, "issue_format": "html", "scenario": value})
            self.assertIn("scenario", response.context["form"].errors)
        malicious = '<p onclick="alert(1)"><b>Safe</b><a href="javascript:alert(1)">text</a><svg onload="alert(1)"></svg></p>'
        self.assertEqual(clean_description(malicious, "html"), "<p><strong>Safe</strong>text</p>")
        self.assertEqual(str(issue_description(malicious, "html")), "<p><strong>Safe</strong>text</p>")
        self.assertEqual(str(issue_description("<b>literal</b>\nNext", "plain")), "&lt;b&gt;literal&lt;/b&gt;<br>Next")
        for value in ["<p>" + "x" * 10000 + "</p>", "&" * 3000]:
            with self.assertRaises(ValidationError): clean_description(value, "html")
