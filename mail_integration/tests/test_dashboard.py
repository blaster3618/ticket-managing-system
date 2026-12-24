from datetime import timedelta

from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from tickets.models import CasePolicy
from ..models import MailboxCursor, MailWorkerState, OutboundMail


class MailDashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            "dashboard-admin",
            email="admin@example.com",
            is_superuser=True,
            must_change_password=False,
        )
        cls.staff = User.objects.create_user(
            "dashboard-staff",
            email="staff@example.com",
            must_change_password=False,
        )
        support, _ = Group.objects.get_or_create(name="Support")
        support.user_set.add(cls.staff)

    def setUp(self):
        self.client.force_login(self.admin)

    def outgoing(self, *, status="sent", sent_sync_status=None, body="Secret body"):
        values = {
            "dedup_key": f"dashboard-{OutboundMail.objects.count()}-{status}",
            "kind": "reply",
            "user": self.admin,
            "recipient": "customer@example.com",
            "subject": "Customer update",
            "body": body,
            "rfc_message_id": f"<dashboard-{OutboundMail.objects.count()}@example.com>",
            "status": status,
            "raw_mime": b"From: support@example.com\n\nDashboard test",
        }
        if sent_sync_status is not None:
            values["sent_sync_status"] = sent_sync_status
        return OutboundMail.objects.create(**values)

    def test_admin_dashboard_shows_operational_state_without_mail_body(self):
        self.outgoing(status="sent", sent_sync_status="failed")
        self.outgoing(status="failed", body="SMTP failure body")
        now = timezone.now()
        MailboxCursor.objects.create(key="INBOX", checked_at=now)
        MailWorkerState.objects.create(pk=1, started_at=now, checked_at=now)

        policy_values = {"solution_timeout_hours": 48}
        policy_values["reminder_stage2_days"] = 2
        policy_values["reminder_stage3_days"] = 4
        CasePolicy.objects.update_or_create(pk=1, defaults=policy_values)

        response = self.client.get(reverse("email_settings"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["delivery_counts"]["sent"], 1)
        self.assertEqual(response.context["delivery_counts"]["failed"], 1)
        self.assertEqual(response.context["sent_sync_failures"].count(), 1)
        self.assertEqual(response.context["sent_sync_counts"]["failed"], 1)
        self.assertTrue(response.context["worker_healthy"])
        self.assertContains(response, "Sent-folder synchronization")
        self.assertContains(response, "Reminder settings")
        self.assertNotContains(response, "Secret body")
        self.assertNotContains(response, "SMTP failure body")

    def test_staff_keeps_incoming_review_without_operational_controls(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("email_settings"))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("delivery_counts", response.context)
        self.assertNotContains(response, "Sent-folder synchronization")
        self.assertContains(response, "Incoming mail")

    def test_stale_worker_is_reported(self):
        MailWorkerState.objects.create(
            pk=1,
            started_at=timezone.now() - timedelta(minutes=10),
            checked_at=timezone.now() - timedelta(seconds=181),
        )

        response = self.client.get(reverse("email_settings"))

        self.assertFalse(response.context["worker_healthy"])
        self.assertTrue(response.context["worker_stale"])
        self.assertContains(response, "Stale")

    def test_sent_retry_only_resets_sent_sync_state(self):
        row = self.outgoing(status="sent", sent_sync_status="failed")
        row.sent_sync_attempts = 3
        row.sent_sync_error = "Folder unavailable"
        row.sent_sync_next_attempt_at = timezone.now() + timedelta(hours=1)
        row.save()

        response = self.client.post(
            reverse("retry_email", args=[row.pk]),
            {"action": "sent_sync"},
        )

        self.assertEqual(response.status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.status, "sent")
        self.assertEqual(row.sent_sync_status, "pending")
        self.assertEqual(row.sent_sync_attempts, 0)
        self.assertEqual(row.sent_sync_error, "")

    def test_welcome_copy_cannot_be_retried_even_before_expiry(self):
        row = self.outgoing(status="sent", sent_sync_status="failed")
        row.kind = "welcome"
        row.expires_at = timezone.now() + timedelta(days=1)
        row.save(update_fields=["kind", "expires_at"])
        response = self.client.get(reverse("email_settings"))
        self.assertFalse(response.context["sent_sync_failures"].exists())
        self.client.post(reverse("retry_email", args=[row.pk]), {"action": "sent_sync"})
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, "failed")

    def test_sent_retry_rejects_missing_mime_and_expired_sensitive_mail(self):
        row = self.outgoing(status="sent", sent_sync_status="failed")
        row.expires_at = timezone.now() - timedelta(seconds=1)
        for kind in ["reset", "verify", "welcome", "email_change", "email_alert"]:
            with self.subTest(kind=kind):
                row.kind = kind
                row.save(update_fields=["kind", "expires_at"])
                self.client.post(reverse("retry_email", args=[row.pk]), {"action": "sent_sync"})
                row.refresh_from_db()
                self.assertEqual(row.sent_sync_status, "failed")

        row.kind = "reply"
        row.expires_at = None
        row.raw_mime = b""
        row.save(update_fields=["kind", "expires_at", "raw_mime"])
        self.client.post(reverse("retry_email", args=[row.pk]), {"action": "sent_sync"})
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, "failed")

    def test_uncertain_smtp_retry_still_requires_explicit_confirmation(self):
        row = self.outgoing(status="uncertain")

        response = self.client.post(reverse("retry_email", args=[row.pk]), {}, follow=True)
        row.refresh_from_db()
        self.assertEqual(row.status, "uncertain")
        self.assertContains(response, "Confirm that you checked delivery")

        response = self.client.post(
            reverse("retry_email", args=[row.pk]),
            {"confirm": "yes"},
        )
        row.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(row.status, "pending")

    def test_older_delivery_failure_remains_accessible(self):
        failed = self.outgoing(status="failed")
        OutboundMail.objects.filter(pk=failed.pk).update(created_at=timezone.now() - timedelta(days=1))
        for _ in range(26):
            self.outgoing()
        response = self.client.get(reverse("email_settings"), {"delivery_state": "attention"})
        self.assertContains(response, reverse("retry_email", args=[failed.pk]))
        response = self.client.get(reverse("email_settings"), {"delivery_page": 2})
        self.assertContains(response, reverse("retry_email", args=[failed.pk]))

    def test_non_admin_cannot_retry_mail(self):
        customer = User.objects.create_user("dashboard-customer", must_change_password=False)
        row = self.outgoing(status="uncertain")
        for user in [self.staff, customer]:
            self.client.force_login(user)
            for payload in [{"confirm": "yes"}, {"action": "sent_sync"}]:
                self.assertEqual(self.client.post(reverse("retry_email", args=[row.pk]), payload).status_code, 403)
        row.refresh_from_db()
        self.assertEqual(row.status, "uncertain")
