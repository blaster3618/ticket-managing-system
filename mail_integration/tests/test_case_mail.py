import io
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from accounts.models import Company, User
from tickets.forms import EmailListField, TicketForm
from tickets.models import Category, Component, Ticket
from tickets.workflow import add_message, create_ticket, transition_ticket, update_case_details
from ..inbound import ingest, poll_inbox
from ..models import EmailProof, InboundMail, MailboxCursor, OutboundMail
from ..services import process_outbox, queue_case


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM='support@example.com',
    MAIL_SUPPORT_ADDRESS='support@example.com',
    MAIL_SMTP_HOST='smtp.example.com',
    PORTAL_BASE_URL='https://portal.example.com',
)
class CaseMailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = Company.objects.create(name='Mail customer')
        cls.customer = User.objects.create_user(
            'customer', email='customer@example.com', first_name='Customer', company=company, must_change_password=False
        )
        cls.staff = User.objects.create_user(
            'staff', email='staff@example.com', is_superuser=True, must_change_password=False
        )
        cls.component = Component.objects.filter(active=True).first()
        EmailProof.objects.create(user=cls.customer, address=cls.customer.email)

    def create_case(self, actor=None, **details):
        return create_ticket(
            actor or self.staff,
            self.customer,
            'Case mail',
            self.component,
            'Example problem',
            '',
            '',
            None,
            'normal',
            **details,
        )

    def test_creation_and_replies_group_customers_and_follow_staff_routing(self):
        ticket = self.create_case(additional_emails=' EXTRA@example.com, customer@example.com, extra@example.com ')
        self.assertEqual(ticket.contact_details['additional_emails'], ['extra@example.com', 'customer@example.com'])
        self.assertSetEqual(
            set(OutboundMail.objects.values_list('recipient', flat=True)),
            {'customer@example.com', 'support@example.com'},
        )
        self.assertEqual(OutboundMail.objects.get(audience='customer').cc, ['extra@example.com'])
        queue_case(ticket)
        self.assertEqual(OutboundMail.objects.count(), 2)
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            self.assertEqual(process_outbox(), 2)
        add_message(self.staff, ticket.pk, 'Public answer', 'public')
        replies = OutboundMail.objects.filter(event__kind='public_reply', audience='customer')
        self.assertSetEqual(set(replies.values_list('recipient', flat=True)), {'customer@example.com'})
        self.assertEqual(replies.get().cc, ['extra@example.com'])
        self.assertTrue(all(row.in_reply_to for row in replies))
        self.assertTrue(all('Public answer' in row.body for row in replies))
        add_message(self.staff, ticket.pk, 'Secret note', 'internal')
        add_message(self.customer, ticket.pk, 'Customer response', 'public')
        self.assertEqual(OutboundMail.objects.count(), 6)

    def test_creation_form_and_details_preserve_multiple_recipients(self):
        self.client.force_login(self.customer)
        response = self.client.post(
            reverse('ticket_create'),
            {
                'requester_name': 'Customer',
                'company_name': 'Mail customer',
                'email': 'customer@example.com',
                'additional_emails': 'one@example.com, two@example.com',
                'subject': 'From form',
                'component': self.component.pk,
                'category': Category.objects.filter(active=True).first().pk,
                'scenario': 'Problem',
                'actual_result': 'Failure',
                'requester_priority': 'normal',
            },
        )
        self.assertEqual(response.status_code, 302)
        ticket = Ticket.objects.get(subject='From form')
        self.assertSetEqual(
            set(OutboundMail.objects.values_list('recipient', flat=True)),
            {'customer@example.com', 'support@example.com'},
        )
        self.assertEqual(OutboundMail.objects.get(audience='customer').cc, ['one@example.com', 'two@example.com'])
        update_case_details(
            self.customer,
            ticket.pk,
            expected_version=ticket.version,
            requester_name='Customer',
            company_name='Mail customer',
            email='customer@example.com',
            additional_emails='two@example.com',
        )
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            self.assertEqual(process_outbox(), 2)
        self.assertEqual(OutboundMail.objects.get(audience='customer').cc, ['two@example.com'])

    def test_invalid_additional_addresses_are_rejected_before_case_creation(self):
        with self.assertRaises(ValidationError):
            self.create_case(additional_emails='valid@example.com, invalid')
        self.assertFalse(Ticket.objects.exists())
        self.assertFalse(OutboundMail.objects.exists())
        form = TicketForm({'additional_emails': 'invalid'}, actor=self.customer)
        self.assertIn('additional_emails', form.errors)

    def test_support_must_select_requester_and_selection_survives_errors(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse('ticket_create'))
        self.assertIsNone(response.context['form']['requester'].value())
        self.assertFalse(response.context['form']['email'].value())
        response = self.client.post(reverse('ticket_create'), {})
        self.assertIn('requester', response.context['form'].errors)
        response = self.client.post(
            reverse('ticket_create'), {'requester': self.customer.pk, 'email': 'edited@example.com extra@example.com'}
        )
        self.assertEqual(str(response.context['form']['requester'].value()), str(self.customer.pk))
        self.assertEqual(response.context['form']['email'].value(), 'edited@example.com extra@example.com')
        self.assertFalse(Ticket.objects.exists())
        self.client.force_login(self.customer)
        response = self.client.get(reverse('ticket_create'))
        self.assertNotIn('requester', response.context['form'].fields)
        self.assertEqual(response.context['form']['email'].value(), self.customer.email)

    def test_email_list_accepts_commas_and_spaces_and_still_validates(self):
        field = EmailListField()
        for separator in [',', ' ', ',  ', '\t', '\n']:
            with self.subTest(separator=separator):
                self.assertEqual(
                    field.clean(separator.join(['ONE@example.com', 'two@example.com', 'one@example.com'])),
                    ['one@example.com', 'two@example.com'],
                )
                with self.assertRaises(ValidationError):
                    field.clean('one@example.com' + separator + 'invalid')
        with self.assertRaises(ValidationError):
            field.clean(' '.join(f'user{i}@example.com' for i in range(12)))

    def test_separated_email_field_saves_and_displays_to_and_cc_recipients(self):
        self.client.force_login(self.customer)
        response = self.client.post(
            reverse('ticket_create'),
            {
                'requester_name': 'Customer',
                'company_name': 'Mail customer',
                'email': 'customer@example.com one@example.com, two@example.com',
                'subject': 'Inline recipients',
                'component': self.component.pk,
                'category': Category.objects.filter(active=True).first().pk,
                'scenario': 'Problem',
                'actual_result': 'Failure',
                'requester_priority': 'normal',
            },
        )
        self.assertEqual(response.status_code, 302)
        ticket = Ticket.objects.get(subject='Inline recipients')
        self.assertEqual(ticket.notification_emails, ['customer@example.com', 'one@example.com', 'two@example.com'])
        response = self.client.get(reverse('ticket_detail', args=[ticket.pk]))
        for number, address in enumerate(ticket.notification_emails):
            label = 'To' if number == 0 else 'Cc'
            self.assertContains(
                response, f'<dt>Notification {label}</dt><dd><a href="mailto:{address}">{address}</a></dd>', html=True
            )
        self.assertEqual(
            response.context['details_form']['email'].value(), 'customer@example.com, one@example.com, two@example.com'
        )
        update_case_details(
            self.customer,
            ticket.pk,
            expected_version=ticket.version,
            requester_name='Customer',
            company_name='Mail customer',
            email='customer@example.com, replacement@example.com',
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.notification_emails, ['customer@example.com', 'replacement@example.com'])

    def test_case_contact_override_is_a_recipient_without_changing_account(self):
        self.create_case(actor=self.customer, email='contact@example.com')
        self.assertEqual(
            list(OutboundMail.objects.filter(audience='customer').values_list('recipient', flat=True)),
            ['contact@example.com'],
        )
        self.assertFalse(OutboundMail.objects.filter(kind='verify').exists())
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, 'customer@example.com')

    def test_public_status_update_is_emailed_to_all_customers(self):
        ticket = self.create_case(additional_emails='extra@example.com')
        transition_ticket(self.staff, ticket.pk, ticket.version, 'pending_customer', 'Please provide the log')
        row = OutboundMail.objects.get(audience='customer', body__contains='Please provide the log')
        self.assertEqual(row.cc, ['extra@example.com'])
        self.assertIn('Awaiting customer', row.body)

    def test_removed_or_disabled_recipients_do_not_receive_pending_mail(self):
        ticket = self.create_case(additional_emails='extra@example.com')
        self.customer.is_active = False
        self.customer.save(update_fields=['is_active'])
        with patch('mail_integration.transport.send', return_value=b'MIME'):
            self.assertEqual(process_outbox(), 1)
        self.assertEqual(OutboundMail.objects.filter(status='cancelled').count(), 1)

    def test_one_failed_audience_does_not_block_other_audience(self):
        from ..transport import DeliveryFailure

        self.create_case(additional_emails='extra@example.com')

        def send(row):
            if row.audience == 'customer':
                raise DeliveryFailure('Recipient rejected')
            return b'MIME'

        with patch('mail_integration.transport.send', side_effect=send):
            self.assertEqual(process_outbox(), 2)
        self.assertEqual(OutboundMail.objects.get(audience='customer').status, 'failed')
        self.assertEqual(OutboundMail.objects.get(kind='notification', audience='staff').status, 'sent')

    def test_legacy_acknowledgement_is_not_sent_again(self):
        ticket = self.create_case()
        row = OutboundMail.objects.get(recipient='customer@example.com')
        row.dedup_key = f'ack:{ticket.pk}'
        row.kind = 'ack'
        row.event = None
        row.audience = ''
        row.save()
        queue_case(ticket)
        self.assertEqual(OutboundMail.objects.filter(recipient='customer@example.com').count(), 1)

    def test_too_many_addresses_and_header_injection_are_rejected(self):
        for value in [
            ','.join(f'user{i}@example.com' for i in range(11)),
            'user@example.com\r\nBcc: victim@example.com',
        ]:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.create_case(additional_emails=value)
        self.assertFalse(OutboundMail.objects.exists())

    def test_only_initial_message_has_created_by_support_label(self):
        ticket = self.create_case()
        add_message(self.customer, ticket.pk, 'Follow up', 'public')
        for viewer in [self.staff, self.customer]:
            self.client.force_login(viewer)
            response = self.client.get(reverse('ticket_detail', args=[ticket.pk]))
            self.assertContains(response, 'Requester (created by support)', count=1)
        own_case = self.create_case(actor=self.customer)
        response = self.client.get(reverse('ticket_detail', args=[own_case.pk]))
        self.assertNotContains(response, '(created by support)')

    def test_extra_recipient_does_not_gain_automatic_incoming_access(self):
        ticket = self.create_case(additional_emails='extra@example.com')
        mail = OutboundMail.objects.get(ticket=ticket, audience='customer')
        raw = (
            f'From: extra@example.com\r\nMessage-ID: <external@example.com>\r\n'
            f'In-Reply-To: {mail.rfc_message_id}\r\nSubject: Re: Case\r\n\r\nReply'
        ).encode()
        row = ingest(raw, 'test-source')
        self.assertEqual(row.status, 'review')
        self.assertFalse(ticket.messages.exists())
