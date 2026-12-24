from datetime import datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Company, User
from tickets.models import CasePolicy, Component
from tickets.workflow import add_message, close_expired_solutions, create_ticket, queue_solution_reminders
from ..models import EmailProof, OutboundMail


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM='support@example.com',
    MAIL_SUPPORT_ADDRESS='support@example.com',
    MAIL_SMTP_HOST='smtp.example.com',
    PORTAL_BASE_URL='https://portal.example.com',
)
class NotificationCopyTests(TestCase):
    def setUp(self):
        company = Company.objects.create(name='Example customer')
        self.customer = User.objects.create_user(
            'copy-customer',
            email='customer@example.com',
            first_name='Customer',
            company=company,
            must_change_password=False,
        )
        self.staff = User.objects.create_user(
            'copy-staff', email='staff@example.com', is_superuser=True, must_change_password=False
        )
        EmailProof.objects.create(user=self.customer, address=self.customer.email)
        CasePolicy.objects.update_or_create(
            pk=1, defaults={'solution_timeout_hours': 72, 'reminder_stage2_days': 2, 'reminder_stage3_days': 1}
        )
        self.start = datetime(2026, 12, 1, 9, tzinfo=datetime_timezone.utc)
        with override_settings(PORTAL_MAIL_ENABLED=False):
            self.ticket = create_ticket(
                self.customer,
                self.customer,
                'Example issue',
                Component.objects.filter(active=True).first(),
                'Initial request',
                '',
                '',
                None,
                'normal',
                additional_emails='colleague@example.com',
            )
            with patch('tickets.workflow.timezone.now', return_value=self.start):
                add_message(self.staff, self.ticket.pk, 'Try the proposed fix.', 'public', next_status='solution_given')
        self.ticket.refresh_from_db()

    def test_both_reminders_warn_of_closure_at_the_actual_local_deadline(self):
        with timezone.override('Asia/Kuala_Lumpur'):
            self.assertEqual(queue_solution_reminders(now=self.start + timedelta(days=2)), 2)
        for kind in ('reminder_stage2', 'reminder_stage3'):
            with self.subTest(kind=kind):
                row = OutboundMail.objects.get(event__kind=kind)
                self.assertEqual(
                    (row.audience, row.recipient, row.cc), ('customer', self.customer.email, ['colleague@example.com'])
                )
                self.assertIn(
                    'Please respond in the support portal by 04 Dec 2026 at 17:00 (Asia/Kuala_Lumpur).', row.body
                )
                self.assertIn('If no action is taken by then, this case will be closed automatically.', row.body)
                self.assertNotIn('Solution deadline:', row.body)
                self.assertNotIn('confirm or reject', row.body)
                self.assertEqual(row.expires_at, self.ticket.solution_expires_at)

    def test_automatic_closure_notifies_both_audiences_without_expired_deadline_or_reply_prompt(self):
        with patch('tickets.workflow.timezone.now', return_value=self.start + timedelta(days=4)):
            self.assertEqual(close_expired_solutions(), 1)
        rows = OutboundMail.objects.filter(event__kind='auto_closed')
        self.assertSetEqual(set(rows.values_list('audience', flat=True)), {'customer', 'staff'})
        for row in rows:
            with self.subTest(audience=row.audience):
                self.assertIn('This case has been closed.', row.body)
                self.assertNotIn('Solution deadline:', row.body)
                self.assertNotIn('because', row.body)
                self.assertNotIn('view this case and reply', row.body)
                self.assertIn(f'https://portal.example.com/tickets/{self.ticket.pk}/', row.body)
        self.assertEqual(rows.get(audience='staff').recipient, self.staff.email)
        self.assertEqual(rows.get(audience='staff').cc, ['support@example.com'])
