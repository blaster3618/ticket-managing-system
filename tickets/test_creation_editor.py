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

    def test_typography_is_allowlisted_and_survives_storage(self):
        source = '<p align="center"><font face="Arial" size="4" color="#123456">Styled</font><span style="background-color:rgb(255, 240, 0);position:fixed;background-image:url(https://evil);font-size:999px" onclick="alert(1)"> highlight</span></p>'
        cleaned = clean_description(source, "html")
        self.assertIn('text-align:center', cleaned)
        self.assertIn('font-family:Arial', cleaned)
        self.assertIn('font-size:14pt', cleaned)
        self.assertIn('color:#123456', cleaned)
        self.assertIn('background-color:rgb(255, 240, 0)', cleaned)
        for unsafe in ['onclick', 'position', 'url(', '999px']: self.assertNotIn(unsafe, cleaned)
        self.assertEqual(clean_description(cleaned, "html"), cleaned)
        self.assertEqual(self.client.post("/tickets/new/", {**self.data, "scenario":source, "issue_format":"html"}).status_code, 302)
        self.assertEqual(Ticket.objects.latest("pk").scenario, cleaned)

    def test_formatted_messages_keep_audience_checks_validation_and_plain_exports(self):
        from .workflow import add_message
        from .models import Message
        url = f"/tickets/{self.ticket.pk}/messages/"
        html = '<p style="text-align:right"><strong>Public reply</strong><span style="color:#123456"> details</span></p>'
        for actor in [self.staff_a, self.customer]:
            self.client.force_login(actor)
            self.assertEqual(self.client.post(url, {"body":html, "body_format":"html", "visibility":"public"}).status_code,302)
            message = Message.objects.latest("pk")
            self.assertEqual(message.body_format, "html")
            self.assertEqual(message.body, html)
            self.assertContains(self.client.get(f"/tickets/{self.ticket.pk}/"), html)
        self.assertEqual(self.client.post(url, {"body":html, "body_format":"html", "visibility":"internal"}).status_code,403)
        private = add_message(self.staff_a, self.ticket.pk, '<p><u>Private formatted note</u></p>', 'internal', body_format='html')
        self.assertNotContains(self.client.get(f"/tickets/{self.ticket.pk}/"), 'Private formatted note')
        response = self.client.post(url, {"body":"<p><br></p>", "body_format":"html", "visibility":"public"})
        self.assertEqual(response.status_code,400)
        self.assertIn('body',response.context['reply_form'].errors)
        with self.assertRaises(ValidationError): add_message(self.customer,self.ticket.pk,'<p><br></p>','public',body_format='html')
        self.client.force_login(self.staff_a)
        self.assertContains(self.client.get(f"/tickets/{self.ticket.pk}/"), '<u>Private formatted note</u>')
        self.staff_a.user_permissions.add(Permission.objects.get(codename="export_reports"))
        response=self.client.get('/reports/messages.csv')
        rows=list(csv.DictReader(io.StringIO(b''.join(response.streaming_content).decode('utf-8-sig'))))
        self.assertEqual(next(row['body'] for row in rows if row['id']==str(private.pk)), 'Private formatted note')
