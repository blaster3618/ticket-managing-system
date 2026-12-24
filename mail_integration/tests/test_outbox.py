from datetime import timedelta
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import Company, User
from tickets.models import Component, TicketEvent
from tickets.workflow import create_ticket

from .. import services
from ..models import OutboundMail
from ..transport import DeliveryFailure


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM="no-reply@example.com",
    MAIL_SMTP_HOST="smtp.example.com",
    PORTAL_BASE_URL="https://portal.example.com",
)
class OutboxTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin", email="admin@example.com", is_superuser=True)

    def test_idle_cycle_cost_does_not_grow_with_failure_history(self):
        with CaptureQueriesContext(connection) as empty:
            services.process_outbox()
        for n in range(20):
            row = services.enqueue(self.admin, "reset", f"failure-{n}", "Reset", "Private link")
            row.status = "failed" if n % 2 else "uncertain"
            row.save()
            services.alert_delivery_failure(row)
        OutboundMail.objects.filter(kind="failure").update(status="sent")
        with patch.object(services, "alert_delivery_failure") as alert, CaptureQueriesContext(connection) as idle:
            self.assertEqual(services.process_outbox(), 0)
        alert.assert_not_called()
        self.assertEqual(len(idle), len(empty))

    def test_bad_configuration_queues_one_alert_when_notification_is_created(self):
        company = Company.objects.create(name="Test company")
        customer = User.objects.create_user(
            "customer", email="customer@example.com", first_name="Cust", company=company
        )
        with override_settings(PORTAL_MAIL_ENABLED=False):
            ticket = create_ticket(
                customer,
                customer,
                "Printer",
                Component.objects.filter(active=True).first(),
                "Cannot print",
                "",
                "",
                None,
                "normal",
            )
        event = TicketEvent.objects.create(ticket=ticket, kind="public_reply", actor=self.admin)
        with override_settings(PORTAL_BASE_URL="http://invalid.example.com"):
            services.notify(event)
            services.notify(event)
        original = OutboundMail.objects.get(kind="notification")
        self.assertEqual(original.status, "failed")
        alert = OutboundMail.objects.get(kind="failure")
        self.assertEqual(alert.dedup_key, f"failure:{original.pk}")
        self.assertEqual(alert.recipient, self.admin.email)

    def test_crash_while_recording_failure_is_recovered_without_resending(self):
        row = services.enqueue(self.admin, "reset", "reset", "Reset", "Private link")
        with (
            patch("mail_integration.transport.send", side_effect=DeliveryFailure("Rejected")),
            patch.object(services, "alert_delivery_failure", side_effect=RuntimeError("Interrupted")),
        ):
            with self.assertRaises(RuntimeError):
                services.process_outbox()
        row.refresh_from_db()
        self.assertEqual(row.status, "sending")
        OutboundMail.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(minutes=6))
        with patch("mail_integration.transport.send", return_value=b"Alert") as send:
            services.process_outbox()
            services.process_outbox()
        row.refresh_from_db()
        self.assertEqual(row.status, "uncertain")
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0].kind, "failure")
        self.assertNotIn("Private link", send.call_args.args[0].body)

    def test_unknown_kind_and_stale_reset_recipient_are_cancelled(self):
        services.enqueue(self.admin, "unsupported", "unknown", "Notice", "Private data")
        services.enqueue(self.admin, "reset", "stale", "Reset", "Private link", recipient="former@example.com")
        with patch("mail_integration.transport.send", return_value=b"Unexpected") as send:
            services.process_outbox()
        send.assert_not_called()
        self.assertEqual(OutboundMail.objects.filter(status="cancelled", body="").count(), 2)

    def test_legacy_welcome_only_sets_a_missing_password_once(self):
        user = User.objects.create_user("legacy", email="legacy@example.com")
        first = services.enqueue(user, "welcome", "first", "Welcome", "")
        duplicate = services.enqueue(user, "welcome", "duplicate", "Welcome", "")
        with patch("mail_integration.transport.send", return_value=b"Welcome MIME") as send:
            self.assertEqual(services.process_outbox(), 1)
        send.assert_called_once()
        user.refresh_from_db()
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.must_change_password)
        first.refresh_from_db()
        duplicate.refresh_from_db()
        self.assertEqual((first.status, first.body, bytes(first.raw_mime)), ("sent", "", b""))
        self.assertEqual(duplicate.status, "cancelled")
