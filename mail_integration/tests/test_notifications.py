from datetime import timedelta
from unittest.mock import patch

from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Company, User
from tickets.models import Component, Ticket, TicketEvent
from tickets.workflow import create_ticket
from .. import services
from ..models import EmailProof, OutboundMail


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM='no-reply@example.com',
    MAIL_SUPPORT_ADDRESS='support@example.com',
    MAIL_SMTP_HOST='smtp.example.com',
    PORTAL_BASE_URL='https://portal.example.com',
)
class NotificationTests(TestCase):
    def setUp(self):
        company = Company.objects.create(name='Notification customer')
        self.customer = User.objects.create_user(
            'notification-customer',
            email='customer@example.com',
            first_name='Customer',
            company=company,
            must_change_password=False,
        )
        self.staff = User.objects.create_user(
            'notification-staff', email='staff@example.com', is_superuser=True, must_change_password=False
        )
        EmailProof.objects.create(user=self.customer, address=self.customer.email)
        with override_settings(PORTAL_MAIL_ENABLED=False):
            self.ticket = create_ticket(
                self.customer,
                self.customer,
                'Printer failure',
                Component.objects.filter(active=True).first(),
                'Cannot print',
                '',
                '',
                None,
                'normal',
                additional_emails='extra@example.com',
            )

    def event(self, kind, actor=None, **after):
        return TicketEvent.objects.create(ticket=self.ticket, actor=actor, kind=kind, visibility='public', after=after)

    def notify(self, event, message=None):
        with transaction.atomic():
            return services.notify(event, message)

    def test_created_has_two_audiences_and_to_cc_once(self):
        event = self.event('created', self.customer)
        self.notify(event)
        self.notify(event)
        self.assertEqual(OutboundMail.objects.count(), 2)
        customers = OutboundMail.objects.get(audience='customer')
        self.assertEqual(customers.recipient, 'customer@example.com')
        self.assertEqual(customers.cc, ['extra@example.com'])
        self.assertEqual(OutboundMail.objects.get(audience='staff').recipient, 'support@example.com')
        self.assertIn('Awaiting support', customers.body)
        self.assertIn('Do not reply', customers.body)
        self.assertIn('https://portal.example.com/tickets/', customers.body)

    def test_customer_reply_excludes_actor_and_promotes_extra(self):
        self.notify(self.event('public_reply', self.customer))
        row = OutboundMail.objects.get(audience='customer')
        self.assertEqual(row.recipient, 'extra@example.com')
        self.assertEqual(row.cc, [])
        self.assertEqual(OutboundMail.objects.filter(audience='staff').count(), 1)

    def test_customer_reply_excludes_their_primary_contact_override(self):
        self.ticket.contact_details['email'] = 'primary@example.com'
        self.ticket.save()
        self.notify(self.event('public_reply', self.customer))
        self.assertEqual(OutboundMail.objects.get(audience='customer').recipient, 'extra@example.com')

    def test_removed_primary_promotes_existing_cc_before_delivery(self):
        self.notify(self.event('created', self.customer))
        self.ticket.contact_details = {'email': 'extra@example.com'}
        self.ticket.save()
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            services.process_outbox()
        row = OutboundMail.objects.get(audience='customer')
        self.assertEqual(row.status, 'sent')
        self.assertEqual(row.recipient, 'extra@example.com')
        self.assertEqual(row.cc, [])

    def test_new_recipient_is_not_added_to_older_queued_content(self):
        self.notify(self.event('created', self.customer))
        self.ticket.contact_details = {'email': 'new@example.com'}
        self.ticket.save()
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            services.process_outbox()
        self.assertEqual(OutboundMail.objects.get(audience='customer').status, 'cancelled')

    def test_reassignment_only_targets_new_owner_and_revalidates_role(self):
        self.ticket.owner = self.staff
        self.ticket.save()
        self.notify(self.event('reassigned', self.staff, owner_id=self.staff.pk))
        self.assertEqual(OutboundMail.objects.count(), 1)
        self.staff.is_superuser = False
        self.staff.save()
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            services.process_outbox()
        self.assertEqual(OutboundMail.objects.get().status, 'cancelled')

    def test_closure_combines_owner_and_support_in_one_staff_email(self):
        self.ticket.owner = self.staff
        self.ticket.status = Ticket.Status.CLOSED
        self.ticket.save()
        self.notify(self.event('duplicate_closed', self.staff))
        self.assertEqual(OutboundMail.objects.count(), 2)
        row = OutboundMail.objects.get(audience='staff')
        self.assertEqual(row.recipient, 'staff@example.com')
        self.assertEqual(row.cc, ['support@example.com'])

    def test_silent_events_do_not_create_mail(self):
        for kind in ['claimed', 'classification_changed', 'priority_override', 'archived', 'restored', 'internal_note']:
            self.notify(self.event(kind, self.staff))
        self.assertFalse(OutboundMail.objects.exists())

    def test_staff_reply_auto_claim_notifies_owner_once(self):
        self.ticket.owner = self.staff
        self.ticket.save()
        self.notify(self.event('public_reply', self.staff, auto_claimed=True, owner_id=self.staff.pk))
        self.assertEqual(OutboundMail.objects.filter(audience='staff').count(), 1)
        self.assertEqual(OutboundMail.objects.filter(audience='customer').count(), 1)

    def test_unverified_primary_queues_single_verification_and_banner(self):
        EmailProof.objects.all().delete()
        self.notify(self.event('created', self.customer))
        self.notify(self.event('public_reply', self.staff))
        self.assertEqual(OutboundMail.objects.filter(kind='verify').count(), 1)
        self.assertEqual(OutboundMail.objects.filter(audience='customer').count(), 2)
        self.assertTrue(all('verify' in row.body.lower() for row in OutboundMail.objects.filter(audience='customer')))
        self.client.force_login(self.customer)
        self.assertContains(self.client.get(reverse('ticket_detail', args=[self.ticket.pk])), 'Verify your email')

    def test_failed_notification_alert_is_deduplicated_without_loop(self):
        from ..transport import DeliveryFailure

        self.ticket.owner = self.staff
        self.ticket.save()
        self.notify(self.event('public_reply', self.staff))
        with patch('mail_integration.transport.send', side_effect=DeliveryFailure('Rejected')):
            services.process_outbox()
            services.process_outbox()
        self.assertEqual(OutboundMail.objects.filter(kind='failure').count(), 1)
        self.assertEqual(OutboundMail.objects.filter(kind='failure').get().recipient, 'staff@example.com')

    def test_action_rollback_rolls_back_queue(self):
        with self.assertRaises(ValueError):
            with transaction.atomic():
                self.notify(self.event('created', self.customer))
                raise ValueError('rollback')
        self.assertFalse(OutboundMail.objects.exists())

    def test_invalid_mail_configuration_keeps_action_and_records_failure(self):
        with override_settings(PORTAL_BASE_URL='http://unsafe.example.com'):
            self.notify(self.event('created', self.customer))
        self.assertEqual(OutboundMail.objects.filter(status='failed').count(), 2)

    def test_sensitive_mime_is_purged_at_expiry_with_mail_disabled(self):
        row = services.enqueue(
            self.customer, 'reset', 'expired-link', 'Reset', 'Secret', expires_at=timezone.now() - timedelta(seconds=1)
        )
        row.raw_mime = b'Secret MIME'
        row.sent_sync_status = 'pending'
        row.save()
        with override_settings(PORTAL_MAIL_ENABLED=False):
            services.process_outbox()
        row.refresh_from_db()
        self.assertEqual(bytes(row.raw_mime), b'')
        self.assertEqual(row.body, '')

    def test_ticket_contact_does_not_require_account_verification(self):
        self.ticket.contact_details['email'] = 'contact@example.com'
        self.ticket.save()
        self.notify(self.event('created', self.customer))
        self.assertFalse(OutboundMail.objects.filter(kind='verify').exists())
        self.assertEqual(OutboundMail.objects.get(audience='customer').recipient, 'contact@example.com')
        self.client.force_login(self.customer)
        self.assertNotContains(self.client.get(reverse('ticket_detail', args=[self.ticket.pk])), 'Verify your email')
        self.assertTrue(services.verified(self.customer))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, 'customer@example.com')

    def test_manual_verification_request_reuses_automatic_email(self):
        EmailProof.objects.all().delete()
        self.notify(self.event('created', self.customer))
        self.client.force_login(self.customer)
        self.client.post(reverse('request_email_verification'))
        self.assertEqual(OutboundMail.objects.filter(kind='verify').count(), 1)

    def test_configuration_retry_restores_portal_link(self):
        EmailProof.objects.all().delete()
        with override_settings(PORTAL_BASE_URL='http://unsafe.example.com'):
            self.notify(self.event('created', self.customer))
        self.assertFalse(OutboundMail.objects.filter(kind='verify').exists())
        OutboundMail.objects.update(status='pending')
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            services.process_outbox()
        row = OutboundMail.objects.get(audience='customer')
        self.assertIn('https://portal.example.com/tickets/', row.body)
        self.assertEqual(row.status, 'sent')
        self.assertEqual(OutboundMail.objects.filter(kind='verify', status='sent').count(), 1)

    def test_promoted_or_changed_ticket_recipient_never_receives_account_token(self):
        EmailProof.objects.all().delete()
        self.ticket.contact_details['email'] = 'contact@example.com'
        self.ticket.save()
        self.notify(self.event('created', self.customer))
        verification = OutboundMail.objects.get(kind='verify')
        self.assertEqual(verification.recipient, self.customer.email)
        self.assertEqual(verification.cc, [])
        self.assertIsNone(verification.ticket_id)
        verification_url = next(line for line in verification.body.splitlines() if line.startswith('https:'))
        self.ticket.contact_details['email'] = 'replacement@example.com'
        self.ticket.save()
        self.notify(self.event('public_reply', self.customer))
        self.assertEqual(OutboundMail.objects.filter(kind='verify').count(), 1)
        for notification in OutboundMail.objects.filter(kind='notification'):
            self.assertNotIn(verification_url, notification.body)
            self.assertNotIn('/verify/', notification.body)
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            services.process_outbox()
        verification.refresh_from_db()
        self.assertEqual(verification.status, 'sent')
        self.assertEqual(
            OutboundMail.objects.get(kind='notification', audience='customer', event__kind='public_reply').recipient,
            'extra@example.com',
        )

    def test_legacy_ticket_verification_is_cancelled_before_delivery(self):
        row = services.enqueue(
            self.customer,
            'verify',
            'obsolete-ticket-verification',
            'Verify',
            'Old link',
            ticket=self.ticket,
            recipient=self.customer.email,
            expires_at=timezone.now() + timedelta(hours=1),
        )
        with patch('mail_integration.transport.send', return_value=b'MIME') as send:
            services.process_outbox()
        send.assert_not_called()
        row.refresh_from_db()
        self.assertEqual((row.status, row.body), ('cancelled', ''))

    def test_profile_changes_do_not_erase_a_verified_ticket_contact(self):
        EmailProof.objects.create(user=self.customer, address='contact@example.com')
        self.client.force_login(self.customer)
        response = self.client.post(
            reverse('profile_settings'),
            {
                'username': self.customer.username,
                'first_name': 'Customer',
                'last_name': '',
                'email': self.customer.email,
                'phone': '',
                'position': '',
                'department': '',
                'font_size': 16,
                'font_family': 'system',
                'time_zone': 'Asia/Kuala_Lumpur',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(EmailProof.objects.filter(user=self.customer, address='contact@example.com').exists())

    def test_solution_transition_combines_final_status_and_message_then_confirmation(self):
        from tickets.models import CasePolicy
        from tickets.workflow import transition_ticket

        CasePolicy.objects.update_or_create(pk=1, defaults={'solution_timeout_hours': 72})
        transition_ticket(
            self.staff, self.ticket.pk, self.ticket.version, 'solution_given', 'Install the corrected driver.'
        )
        row = OutboundMail.objects.get(audience='customer')
        self.assertIn('Install the corrected driver.', row.body)
        self.assertIn('Solution proposed', row.body)
        self.assertIn('Solution deadline:', row.body)
        self.assertEqual(OutboundMail.objects.filter(audience='staff').count(), 1)
        self.ticket.refresh_from_db()
        transition_ticket(self.customer, self.ticket.pk, self.ticket.version, 'closed', '')
        customer = OutboundMail.objects.get(audience='customer', event__kind='solution_confirmed')
        self.assertEqual(customer.recipient, 'customer@example.com')
        self.assertIn('Closed', customer.body)
        self.assertEqual(
            OutboundMail.objects.get(audience='staff', event__kind='solution_confirmed').recipient, 'staff@example.com'
        )

    def test_pending_reminder_is_cancelled_on_rejection(self):
        import uuid
        from tickets.workflow import transition_ticket

        self.ticket.owner = self.staff
        self.ticket.status = Ticket.Status.SOLUTION_GIVEN
        self.ticket.solution_cycle = uuid.uuid4()
        self.ticket.solution_expires_at = timezone.now() + timedelta(days=1)
        self.ticket.resolved_at = timezone.now() - timedelta(days=2)
        self.ticket.save()
        self.notify(self.event('reminder_stage2', solution_cycle=str(self.ticket.solution_cycle)))
        reminder = OutboundMail.objects.get(audience='customer')
        transition_ticket(self.customer, self.ticket.pk, self.ticket.version, 'not_solved', 'Still failing')
        reminder.refresh_from_db()
        self.assertEqual(reminder.status, 'cancelled')
        self.assertEqual(reminder.body, '')

    def test_transient_failure_retries_but_uncertain_does_not(self):
        from ..transport import DeliveryFailure

        self.ticket.owner = self.staff
        self.ticket.save()
        self.notify(self.event('public_reply', self.staff))
        with patch('mail_integration.transport.send', side_effect=DeliveryFailure('Try later', retry=True)):
            services.process_outbox()
        row = OutboundMail.objects.get(kind='notification')
        self.assertEqual((row.status, row.attempts), ('pending', 1))
        self.assertGreater(row.next_attempt_at, timezone.now())
        OutboundMail.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now())
        with patch('mail_integration.transport.send', side_effect=DeliveryFailure('Connection lost', uncertain=True)):
            services.process_outbox(limit=1)
        row.refresh_from_db()
        self.assertEqual((row.status, row.attempts), ('uncertain', 2))
        with patch('mail_integration.transport.send', return_value=b'Alert MIME'):
            services.process_outbox()
        row.refresh_from_db()
        self.assertEqual((row.status, row.attempts), ('uncertain', 2))

    def test_legacy_inflight_delivery_is_held_and_alerted(self):
        self.notify(self.event('public_reply', self.staff))
        row = OutboundMail.objects.get(audience='customer')
        row.status = 'sending'
        row.next_attempt_at = timezone.now() - timedelta(minutes=6)
        row.save()
        with patch('mail_integration.transport.send', return_value=b'Alert MIME'):
            services.process_outbox()
        row.refresh_from_db()
        self.assertEqual(row.status, 'uncertain')
        self.assertEqual(OutboundMail.objects.filter(kind='failure').count(), 1)

    def test_failure_alert_moves_to_admin_if_owner_is_deactivated(self):
        self.ticket.owner = self.staff
        self.ticket.save()
        self.notify(self.event('public_reply', self.staff))
        row = OutboundMail.objects.get(audience='customer')
        services.alert_delivery_failure(row)
        self.staff.is_active = False
        self.staff.save()
        User.objects.create_user('replacement-admin', email='admin@example.com', is_superuser=True)
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            services.process_outbox()
        alert = OutboundMail.objects.get(kind='failure')
        self.assertEqual((alert.status, alert.recipient), ('sent', 'admin@example.com'))
