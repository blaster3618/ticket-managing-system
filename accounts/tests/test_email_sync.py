"""Primary-email synchronization without changing custom contacts or delivery history."""

from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlsplit
import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from mail_integration.models import EmailProof, OutboundMail
from mail_integration.services import notify, process_outbox, queue_welcome
from tickets.models import Component, TicketEvent
from tickets.workflow import create_ticket
from ..forms import ProfileForm
from ..models import Company, User


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM='no-reply@example.com',
    MAIL_SUPPORT_ADDRESS='support@example.com',
    MAIL_SMTP_HOST='smtp.example.com',
    PORTAL_BASE_URL='https://portal.example.com',
)
class EmailContactSyncTests(TestCase):
    def setUp(self):
        company = Company.objects.create(name='Email synchronization customer')
        self.customer = User.objects.create_user(
            'sync-customer',
            password='current-password',
            first_name='Customer',
            email='original@example.com',
            company=company,
            must_change_password=False,
        )
        self.staff = User.objects.create_user(
            'sync-admin',
            password='admin-password',
            email='owner@example.com',
            is_superuser=True,
            is_staff=True,
            must_change_password=False,
        )
        EmailProof.objects.create(user=self.customer, address=self.customer.email)
        self.ticket = self.case()
        self.client.force_login(self.customer)

    def case(self, email=None):
        with override_settings(PORTAL_MAIL_ENABLED=False):
            return create_ticket(
                self.customer,
                self.customer,
                'Email contact example',
                Component.objects.filter(active=True).first(),
                'Example issue',
                '',
                '',
                None,
                'normal',
                email=email,
                phone='12345678',
                additional_emails='copy@example.com',
            )

    def request_change(self, address='replacement@example.com'):
        self.customer.refresh_from_db()
        data = {field: getattr(self.customer, field) for field in ProfileForm.Meta.fields}
        data.update(email=address, current_password='current-password')
        self.assertEqual(self.client.post(reverse('profile_settings'), data).status_code, 302)
        row = OutboundMail.objects.filter(kind='email_change').latest('created_at')
        return urlsplit(next(line for line in row.body.splitlines() if line.startswith('https://'))).path

    def queue_case(self, ticket=None, kind='created', actor=None):
        ticket = ticket or self.ticket
        event = TicketEvent.objects.create(ticket=ticket, actor=actor or self.customer, kind=kind, visibility='public')
        notify(event)
        return OutboundMail.objects.get(event=event, audience='customer')

    def mail(self, *, status='pending', kind='notification', **overrides):
        key = uuid.uuid4().hex
        event = TicketEvent.objects.create(
            ticket=overrides.get('ticket') or self.ticket, actor=self.staff, kind='public_reply', visibility='public'
        )
        values = dict(
            kind=kind,
            user=self.customer,
            ticket=self.ticket,
            event=event,
            audience='customer',
            recipient=self.customer.email,
            cc=['copy@example.com'],
            subject='Existing case update',
            body='Existing message',
            dedup_key=key,
            rfc_message_id=f'<{key}@example.com>',
            status=status,
            attempts=2,
            next_attempt_at=timezone.now() + timedelta(hours=1),
            raw_mime=b'Original MIME',
            sent_sync_status='pending',
        )
        values.update(overrides)
        return OutboundMail.objects.create(**values)

    def change_directly(self, user, address):
        from ..account_identity import sync_email_contacts

        with transaction.atomic():
            current = User.objects.select_for_update().get(pk=user.pk)
            previous = current.email
            current.email = address
            current.save(update_fields=['email'])
            sync_email_contacts(current, previous)
        user.refresh_from_db()

    def test_confirmation_updates_matching_cases_and_queue_but_not_pending_or_custom_contacts(self):
        custom = self.case('case-contact@example.com')
        disabled = self.case('')
        custom_before = dict(custom.contact_details)
        row = self.queue_case()
        custom_row = self.queue_case(custom)
        contacts_before = dict(self.ticket.contact_details)
        version_before = self.ticket.version
        link = self.request_change()
        self.ticket.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual(self.ticket.contact_details, contacts_before)
        self.assertEqual(row.recipient, 'original@example.com')
        self.assertEqual(self.client.post(link).status_code, 302)
        self.customer.refresh_from_db()
        self.ticket.refresh_from_db()
        row.refresh_from_db()
        custom.refresh_from_db()
        custom_row.refresh_from_db()
        disabled.refresh_from_db()
        self.assertEqual(self.customer.email, 'replacement@example.com')
        self.assertEqual(self.ticket.contact_details, {**contacts_before, 'email': self.customer.email})
        self.assertEqual(self.ticket.version, version_before + 1)
        self.assertEqual((row.recipient, row.cc), (self.customer.email, ['copy@example.com']))
        self.assertEqual(custom.contact_details, custom_before)
        self.assertEqual(custom_row.recipient, 'case-contact@example.com')
        self.assertEqual(disabled.contact_email, '')
        event = self.ticket.events.get(kind='email_synchronized')
        self.assertEqual(event.visibility, 'internal')
        self.assertFalse(custom.events.filter(kind='email_synchronized').exists())
        future = self.queue_case(kind='public_reply', actor=self.staff)
        self.assertEqual(future.recipient, self.customer.email)
        alerts = OutboundMail.objects.filter(kind='email_alert')
        self.assertEqual(set(alerts.values_list('recipient', flat=True)), {'original@example.com'})
        with patch('mail_integration.transport.send', return_value=b'New MIME'):
            process_outbox()
        row.refresh_from_db()
        self.assertEqual((row.status, row.recipient), ('sent', self.customer.email))

    @override_settings(PORTAL_MAIL_ENABLED=False)
    def test_admin_email_change_synchronizes_case_contacts_even_without_mail_configuration(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse('admin:accounts_user_change', args=[self.customer.pk]),
            {
                'username': self.customer.username,
                'first_name': 'Customer',
                'last_name': '',
                'email': 'admin-replacement@example.com',
                'role': 'customer',
                'is_active': 'on',
                'company': self.customer.company_id,
                'date_joined_0': '2026-01-01',
                'date_joined_1': '00:00:00',
                '_save': 'Save',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.contact_email, 'admin-replacement@example.com')
        self.assertEqual(self.customer.email, self.ticket.contact_email)
        self.assertFalse(OutboundMail.objects.exists())

    def test_retarget_preserves_retry_state_and_leaves_sent_inflight_uncertain_and_alerts_unchanged(self):
        rows = {status: self.mail(status=status) for status in ['pending', 'failed', 'sent', 'sending', 'uncertain']}
        alert = self.mail(kind='email_alert', ticket=None, event=None, audience='', cc=[])
        snapshots = {status: OutboundMail.objects.filter(pk=row.pk).values().get() for status, row in rows.items()}
        self.change_directly(self.customer, 'replacement@example.com')
        for status, row in rows.items():
            row.refresh_from_db()
            with self.subTest(status=status):
                if status in {'pending', 'failed'}:
                    self.assertEqual(row.recipient, self.customer.email)
                    self.assertEqual(row.status, status)
                    self.assertEqual((row.attempts, row.next_attempt_at), (2, snapshots[status]['next_attempt_at']))
                    self.assertEqual(bytes(row.raw_mime), b'')
                    self.assertEqual(row.cc, ['copy@example.com'])
                else:
                    self.assertEqual(OutboundMail.objects.filter(pk=row.pk).values().get(), snapshots[status])
        alert.refresh_from_db()
        self.assertEqual((alert.recipient, bytes(alert.raw_mime)), ('original@example.com', b'Original MIME'))
        failed = rows['failed']
        self.client.force_login(self.staff)
        self.assertEqual(
            self.client.post(reverse('retry_email', args=[failed.pk]), {'confirm': 'yes'}).status_code, 302
        )
        with patch('mail_integration.transport.send', return_value=b'Retried MIME'):
            process_outbox()
        failed.refresh_from_db()
        self.assertEqual((failed.status, failed.recipient), ('sent', self.customer.email))

    def test_current_owner_notifications_follow_staff_email_without_retargeting_other_case_contacts(self):
        self.ticket.owner = self.staff
        self.ticket.save(update_fields=['owner'])
        event = TicketEvent.objects.create(ticket=self.ticket, actor=self.customer, kind='created', visibility='public')
        notify(event)
        owner_row = OutboundMail.objects.get(event=event, audience='staff')
        customer_row = OutboundMail.objects.get(event=event, audience='customer')
        unrelated = self.case()
        unrelated_row = self.mail(ticket=unrelated, user=None, audience='staff', recipient=self.staff.email)
        self.change_directly(self.staff, 'new-owner@example.com')
        owner_row.refresh_from_db()
        customer_row.refresh_from_db()
        unrelated_row.refresh_from_db()
        self.assertEqual(owner_row.recipient, 'new-owner@example.com')
        self.assertEqual(customer_row.recipient, 'original@example.com')
        self.assertEqual(unrelated_row.recipient, 'owner@example.com')
        with patch('mail_integration.transport.send', return_value=b'Owner MIME'):
            process_outbox()
        owner_row.refresh_from_db()
        self.assertEqual(owner_row.status, 'sent')

    def test_unsent_welcome_and_legacy_requester_messages_follow_same_account(self):
        welcome = queue_welcome(self.customer, 'current-password')
        ack = self.mail(kind='ack', event=None, audience='', cc=[])
        reply = self.mail(kind='reply', event=None, audience='', cc=[])
        self.change_directly(self.customer, 'replacement@example.com')
        for row in (welcome, ack, reply):
            row.refresh_from_db()
            self.assertEqual(row.recipient, self.customer.email)
        with patch('mail_integration.transport.send', return_value=b'Welcome MIME'):
            process_outbox()
        welcome.refresh_from_db()
        self.assertEqual((welcome.status, welcome.recipient), ('sent', self.customer.email))

    def test_confirmation_failure_rolls_back_identity_contacts_queue_and_sync_event(self):
        row = self.queue_case()
        link = self.request_change()
        with patch('accounts.password_reset.queue_email_alert', side_effect=ValidationError('Alert failed.')):
            self.assertEqual(self.client.post(link).status_code, 400)
        self.customer.refresh_from_db()
        self.ticket.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual((self.customer.email, self.ticket.contact_email, row.recipient), ('original@example.com',) * 3)
        self.assertEqual(self.customer.pending_email, 'replacement@example.com')
        self.assertFalse(self.ticket.events.filter(kind='email_synchronized').exists())

    def test_admin_removal_cancels_private_mail_and_promotes_only_existing_case_cc(self):
        only_primary = self.mail(cc=[])
        with_copy = self.mail()
        welcome = queue_welcome(self.customer, 'current-password')
        tokens = [self.mail(kind=kind, ticket=None, event=None, audience='', cc=[]) for kind in ('verify', 'reset')]
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse('admin:accounts_user_change', args=[self.customer.pk]),
            {
                'username': self.customer.username,
                'first_name': 'Customer',
                'last_name': '',
                'email': '',
                'role': 'customer',
                'is_active': 'on',
                'company': self.customer.company_id,
                'date_joined_0': '2026-01-01',
                'date_joined_1': '00:00:00',
                '_save': 'Save',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual((self.customer.email, self.ticket.contact_email), ('', ''))
        self.assertEqual(self.ticket.contact_details['additional_emails'], ['copy@example.com'])
        for row in (only_primary, welcome, *tokens):
            row.refresh_from_db()
            self.assertEqual((row.status, row.body, bytes(row.raw_mime)), ('cancelled', '', b''))
        with_copy.refresh_from_db()
        self.assertEqual((with_copy.status, with_copy.recipient, with_copy.cc), ('pending', 'copy@example.com', []))
        self.assertEqual(OutboundMail.objects.get(kind='email_alert').recipient, 'original@example.com')

    def test_replacement_already_in_cc_is_delivered_once_without_changing_case_cc(self):
        original_cc = ['replacement@example.com', 'copy@example.com']
        self.ticket.contact_details['additional_emails'] = original_cc
        self.ticket.save(update_fields=['contact_details'])
        row = self.queue_case()
        self.change_directly(self.customer, 'replacement@example.com')
        row.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual((row.recipient, row.cc), ('replacement@example.com', ['copy@example.com']))
        self.assertEqual(self.ticket.contact_details['additional_emails'], original_cc)
        with patch('mail_integration.transport.send', return_value=b'Deduplicated MIME') as send:
            process_outbox()
        customer_deliveries = [call.args[0] for call in send.call_args_list if call.args[0].pk == row.pk]
        self.assertEqual(len(customer_deliveries), 1)
        self.assertEqual(customer_deliveries[0].cc, ['copy@example.com'])

    def test_legacy_creator_ack_follows_creator_email_without_changing_customer_contact(self):
        self.ticket.created_by = self.staff
        self.ticket.save(update_fields=['created_by'])
        row = self.mail(
            kind='ack',
            user=self.staff,
            recipient=self.staff.email,
            event=None,
            audience='',
            cc=[],
            next_attempt_at=timezone.now(),
        )
        self.change_directly(self.staff, 'new-owner@example.com')
        row.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual(row.recipient, 'new-owner@example.com')
        self.assertEqual(self.ticket.contact_email, 'original@example.com')
        with patch('mail_integration.transport.send', return_value=b'Creator MIME'):
            process_outbox()
        row.refresh_from_db()
        self.assertEqual(row.status, 'sent')

    def test_confirmed_change_cancels_old_private_tokens_instead_of_retargeting_them(self):
        tokens = [self.mail(kind=kind, ticket=None, event=None, audience='', cc=[]) for kind in ('verify', 'reset')]
        link = self.request_change()
        self.assertEqual(self.client.post(link).status_code, 302)
        for row in tokens:
            row.refresh_from_db()
            self.assertEqual(
                (row.recipient, row.status, row.body, bytes(row.raw_mime)),
                ('original@example.com', 'cancelled', '', b''),
            )
