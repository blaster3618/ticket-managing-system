import csv
from io import StringIO

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Company, Entity, User
from mail_integration.models import EmailProof, OutboundMail
from mail_integration.services import notify
from ..models import Ticket, TicketEvent


class EntityOutputTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name='Entity output company')
        self.customer = User.objects.create_user(
            'entity-output-customer',
            first_name='Customer',
            company=self.company,
            email='customer@example.com',
            must_change_password=False,
        )
        self.staff = User.objects.create_user(
            'entity-output-staff', is_superuser=True, email='staff@example.com', must_change_password=False
        )
        self.entity = Entity.objects.create(company=self.company, name='Original entity')
        self.ticket = Ticket.objects.create(
            requester=self.customer,
            created_by=self.customer,
            company=self.company,
            company_name_at_submission=self.company.name,
            requester_name_at_submission='Customer',
            entity=self.entity,
            entity_name_at_submission='Original entity',
            subject='Entity output case',
            scenario='Problem',
            requester_priority='normal',
            contact_details={'email': self.customer.email, 'additional_emails': ['copy@example.com']},
        )

    def test_detail_and_transcript_escape_the_snapshot_after_entity_rename(self):
        self.ticket.entity_name_at_submission = '<script>alert("entity")</script> & Original'
        self.ticket.save(update_fields=['entity_name_at_submission'])
        self.entity.name = 'Renamed entity'
        self.entity.save(update_fields=['name'])
        self.client.force_login(self.staff)
        for route in ('ticket_detail', 'conversation_export'):
            with self.subTest(route=route):
                response = self.client.get(reverse(route, args=[self.ticket.pk]))
                self.assertContains(response, '&lt;script&gt;alert(&quot;entity&quot;)&lt;/script&gt; &amp; Original')
                self.assertNotContains(response, '<script>alert("entity")</script>')
                self.assertNotContains(response, 'Renamed entity')
        self.client.force_login(self.customer)
        response = self.client.get(reverse('ticket_detail', args=[self.ticket.pk]))
        self.assertContains(response, '<dt>Company</dt>')
        self.assertNotIn('entity', response.context['details_form'].fields)

    def test_csv_exports_entity_id_and_safe_snapshot_after_entity_rename(self):
        self.ticket.entity_name_at_submission = '=SUM(1,1)'
        self.ticket.save(update_fields=['entity_name_at_submission'])
        self.entity.name = 'Renamed entity'
        self.entity.save(update_fields=['name'])
        self.client.force_login(self.staff)
        response = self.client.get(reverse('report_download', args=['tickets']))
        rows = list(csv.DictReader(StringIO(b''.join(response.streaming_content).decode('utf-8-sig'))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].get('entity_id'), str(self.entity.pk))
        self.assertEqual(rows[0].get('entity_name_at_submission'), "'=SUM(1,1)")
        self.assertEqual(rows[0]['schema_version'], '7')

    def test_legacy_cases_display_group_name_and_preserve_empty_entity_export(self):
        self.ticket.entity = self.company.entities.get(is_parent=True)
        self.ticket.entity_name_at_submission = ''
        self.ticket.save(update_fields=['entity', 'entity_name_at_submission'])
        self.client.force_login(self.staff)
        response = self.client.get(reverse('ticket_detail', args=[self.ticket.pk]))
        self.assertContains(response, f'<dt>Company</dt><dd>{self.company.name}</dd>', html=True)
        response = self.client.get(reverse('conversation_export', args=[self.ticket.pk]))
        self.assertContains(response, f'Company: {self.company.name}')
        response = self.client.get(reverse('report_download', args=['tickets']))
        row = next(csv.DictReader(StringIO(b''.join(response.streaming_content).decode('utf-8-sig'))))
        self.assertEqual(row.get('entity_id'), str(self.ticket.entity_id))
        self.assertEqual(row.get('entity_name_at_submission'), '')

    @override_settings(
        PORTAL_MAIL_ENABLED=True,
        MAIL_FROM='no-reply@example.com',
        MAIL_SUPPORT_ADDRESS='support@example.com',
        PORTAL_BASE_URL='https://portal.example.com',
    )
    def test_notifications_share_snapshot_content_without_extra_recipients(self):
        self.entity.name = 'Renamed entity'
        self.entity.save(update_fields=['name'])
        EmailProof.objects.create(user=self.customer, address=self.customer.email)
        event = TicketEvent.objects.create(ticket=self.ticket, actor=self.customer, kind='created', visibility='public')
        notify(event)
        rows = OutboundMail.objects.filter(event=event)
        self.assertEqual(rows.count(), 2)
        customer = rows.get(audience='customer')
        staff = rows.get(audience='staff')
        self.assertEqual((customer.recipient, customer.cc), ('customer@example.com', ['copy@example.com']))
        self.assertEqual((staff.recipient, staff.cc), ('support@example.com', []))
        self.assertEqual(customer.body, staff.body)
        self.assertIn('\nCompany: Original entity\n', customer.body)
        self.assertNotIn('Renamed entity', customer.body)
        self.assertEqual(set(rows.values_list('status', flat=True)), {'pending'})

    @override_settings(
        PORTAL_MAIL_ENABLED=True,
        MAIL_FROM='no-reply@example.com',
        MAIL_SUPPORT_ADDRESS='support@example.com',
        PORTAL_BASE_URL='https://portal.example.com',
    )
    def test_legacy_notifications_display_the_group_name_as_company(self):
        self.ticket.entity = self.company.entities.get(is_parent=True)
        self.ticket.entity_name_at_submission = ''
        self.ticket.save(update_fields=['entity', 'entity_name_at_submission'])
        EmailProof.objects.create(user=self.customer, address=self.customer.email)
        event = TicketEvent.objects.create(ticket=self.ticket, actor=self.customer, kind='created', visibility='public')
        notify(event)
        rows = OutboundMail.objects.filter(event=event)
        self.assertEqual(rows.count(), 2)
        for row in rows:
            self.assertIn(f'\nCompany: {self.company.name}\n', row.body)
