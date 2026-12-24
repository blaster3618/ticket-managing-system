from io import StringIO

from django.core.management import call_command
from django.db import transaction
from django.test import TestCase
from django.urls import reverse

from tickets.models import Component, ConfigurationEvent, ExportEvent, Message, TicketEvent
from tickets.workflow import create_ticket
from ..audit import current_actor
from ..models import ActivityLog, Company, User


class BusinessAuditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('audit-admin', is_superuser=True, must_change_password=False)
        cls.customer = User.objects.create_user(
            'audit-customer',
            first_name='Audit customer',
            company=Company.objects.create(name='Audit company'),
            email='audit@example.com',
            must_change_password=False,
        )
        cls.ticket = create_ticket(
            cls.admin,
            cls.customer,
            'Subject',
            Component.objects.filter(active=True).first(),
            'Private issue body',
            '',
            '',
            None,
            'normal',
        )

    def test_existing_events_mirror_once_and_omit_free_text(self):
        event = TicketEvent.objects.create(
            ticket=self.ticket,
            actor=self.admin,
            kind='status_changed',
            visibility='public',
            before={'status': 'pending_support', 'password': 'secret'},
            after={'status': 'pending_customer', 'body': 'Private reply'},
            reason='Private note',
        )
        Message.objects.create(ticket=self.ticket, author=self.customer, body='Private reply', visibility='public')
        ConfigurationEvent.objects.create(
            actor=self.admin, before={'idle_timeout_hours': 10}, after={'idle_timeout_hours': 12}
        )
        ExportEvent.objects.create(
            actor=self.admin,
            dataset='tickets',
            filters={'q': 'Private search', 'status': 'pending_customer'},
            ticket_count=1,
        )
        entry = ActivityLog.objects.get(source_ref=f'tickets.ticketevent:{event.pk}')
        self.assertEqual(entry.created_at, event.created_at)
        self.assertEqual(
            entry.details,
            {'before': {'status': 'pending_support'}, 'after': {'status': 'pending_customer'}, 'visibility': 'public'},
        )
        self.assertEqual(ActivityLog.objects.get(action='reply_added').actor, self.customer)
        self.assertEqual(
            ActivityLog.objects.get(action='configuration_changed').details['after'], {'idle_timeout_hours': 12}
        )
        self.assertEqual(
            ActivityLog.objects.get(action='data_exported').details['filters'], {'status': 'pending_customer'}
        )
        count = ActivityLog.objects.count()
        ActivityLog.objects.filter(pk=entry.pk).delete()
        call_command('backfill_activity', stdout=StringIO())
        call_command('backfill_activity', stdout=StringIO())
        self.assertEqual(ActivityLog.objects.count(), count)
        self.assertNotIn('Private', str(list(ActivityLog.objects.values_list('details', flat=True))))

    def test_failed_transaction_does_not_leave_successful_events(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                Message.objects.create(ticket=self.ticket, author=self.customer, body='Draft', visibility='public')
                raise RuntimeError('cancel')
        self.assertFalse(ActivityLog.objects.filter(action='reply_added').exists())

    def test_request_actor_is_reset_and_case_views_are_recorded(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse('ticket_detail', args=[self.ticket.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ActivityLog.objects.get(action='case_viewed').actor, self.customer)
        self.assertIsNone(current_actor.get())
        response = self.client.get(reverse('activity_log'), {'token': 'Must not record URL parameters'})
        self.assertEqual(response.status_code, 403)
        entry = ActivityLog.objects.get(action='permission_denied')
        self.assertEqual(entry.actor, self.customer)
        self.assertEqual(entry.target_id, 'activity_log')
        self.assertEqual(entry.details, {})
        self.assertIsNone(current_actor.get())
