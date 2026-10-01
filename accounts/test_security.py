from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from tickets.test_workflow import WorkflowFixture

class LoginProtectionTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()
        self.customer.set_password("Pilot-Test-Password-8293!")
        self.customer.save()

    def test_login_and_admin_lock_out_after_ten_failures_and_cool_off(self):
        from axes.models import AccessAttempt
        for url in ["/accounts/login/", "/admin/login/"]:
            AccessAttempt.objects.all().delete()
            for attempt in range(10):
                response = self.client.post(url, {"username":self.customer.username,"password":"wrong"})
                if attempt < 9: self.assertEqual(response.status_code, 200)
            self.assertEqual(response.status_code, 429)
            response = self.client.post("/accounts/login/", {"username":self.customer.username,"password":"Pilot-Test-Password-8293!"})
            self.assertEqual(response.status_code, 429)
            AccessAttempt.objects.update(attempt_time=timezone.now()-timedelta(minutes=16))
            response = self.client.post("/accounts/login/", {"username":self.customer.username,"password":"Pilot-Test-Password-8293!"})
            self.assertEqual(response.status_code, 302)
            self.client.logout()

    def test_spoofed_forwarded_address_cannot_bypass_limit(self):
        for i in range(11):
            response = self.client.post("/accounts/login/", {"username":self.customer.username,"password":"wrong"}, HTTP_X_FORWARDED_FOR=f"192.0.2.{i}")
        self.assertEqual(response.status_code, 429)

    def test_csrf_and_forged_audience_leave_case_unchanged(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.customer)
        url = f"/tickets/{self.ticket.pk}/messages/"
        self.assertEqual(client.post(url,{"body":"bad","visibility":"public"}).status_code,403)
        client.get(f"/tickets/{self.ticket.pk}/")
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post(url,{"body":"bad","visibility":"internal","csrfmiddlewaretoken":token}).status_code,403)
        self.assertFalse(self.ticket.messages.exists())
        self.assertEqual(client.post(url,{"body":"okay","visibility":"public","csrfmiddlewaretoken":token}).status_code,302)

    def test_message_database_failure_rolls_back_message_and_timestamps(self):
        from django.db import DatabaseError
        from tickets.workflow import add_message
        original = self.ticket.public_updated_at
        with patch("tickets.workflow.Ticket.save",side_effect=DatabaseError("write failed")):
            with self.assertRaises(DatabaseError): add_message(self.customer,self.ticket.pk,"Do not lose state","public")
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.public_updated_at,original)
        self.assertFalse(self.ticket.messages.exists())
