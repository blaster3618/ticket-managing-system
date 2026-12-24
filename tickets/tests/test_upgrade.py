from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Company, User
from ..case_policy import CasePolicyForm
from ..forms import TransitionForm
from ..models import CasePolicy, Component, Ticket
from .. import workflow
from ..workflow import add_message, create_ticket, transition_ticket


class ReminderPolicyTests(SimpleTestCase):
    def test_reminder_order_and_solution_start_are_validated(self):
        for stage2, stage3 in [(1, 2), (2, 2), (3, 0), (0, 3), (1.5, 0)]:
            with self.subTest(stage2=stage2, stage3=stage3):
                form = CasePolicyForm(
                    {'solution_timeout_hours': 72, 'reminder_stage2_days': stage2, 'reminder_stage3_days': stage3}
                )
                self.assertFalse(form.is_valid())

    def test_disabled_stages_do_not_restrict_remaining_stage(self):
        for stage2, stage3 in [(2, 1), (2, 0), (0, 1), (0, 0)]:
            with self.subTest(stage2=stage2, stage3=stage3):
                form = CasePolicyForm(
                    {'solution_timeout_hours': 72, 'reminder_stage2_days': stage2, 'reminder_stage3_days': stage3}
                )
                self.assertTrue(form.is_valid(), form.errors)


class TicketUpgradeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user('upgrade-staff', is_superuser=True, must_change_password=False)
        cls.customer = User.objects.create_user(
            'upgrade-customer',
            first_name='Customer',
            company=Company.objects.create(name='Upgrade customer'),
            must_change_password=False,
        )
        cls.ticket = create_ticket(
            cls.staff,
            cls.customer,
            'Upgrade case',
            Component.objects.filter(active=True).first(),
            'Problem',
            '',
            '',
            None,
            'normal',
        )

    def setUp(self):
        self.client.force_login(self.customer)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = self.settings(PRIVATE_ATTACHMENT_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def file(self, name='example.txt', data=b'Example'):
        return SimpleUploadedFile(name, data, content_type='text/plain')

    def test_third_party_transition_is_removed_but_existing_ticket_is_readable(self):
        form = TransitionForm(ticket=self.ticket, support=True)
        self.assertNotIn('waiting_third_party', dict(form.fields['target_status'].choices))
        with self.assertRaises(ValidationError):
            transition_ticket(
                self.staff, self.ticket.pk, self.ticket.version, 'waiting_third_party', 'Waiting for vendor'
            )
        Ticket.objects.filter(pk=self.ticket.pk).update(status='waiting_third_party')
        self.assertEqual(self.client.get(reverse('ticket_detail', args=[self.ticket.pk])).status_code, 200)

    def test_standalone_upload_is_rejected(self):
        page = self.client.get(reverse('ticket_detail', args=[self.ticket.pk]))
        self.assertNotContains(page, 'Upload case files')
        self.assertContains(page, 'composer-attachments')
        response = self.client.post(reverse('attachment_upload', args=[self.ticket.pk]), {'files': self.file()})
        self.assertEqual(response.status_code, 403)
        response = self.client.post(
            reverse('attachment_upload', args=[self.ticket.pk]), {'retry_token': 'malformed', 'files': self.file()}
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.ticket.attachments.exists())

    def test_failed_reply_upload_can_retry_without_creating_another_message(self):
        with patch('tickets.attachments.write_private_file', side_effect=OSError):
            response = self.client.post(
                reverse('message_create', args=[self.ticket.pk]),
                {'body': 'Here is the evidence', 'visibility': 'public', 'files': self.file()},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
        payload = response.json()
        self.assertIn('retry_token', payload)
        self.ticket.refresh_from_db()
        version = self.ticket.version
        response = self.client.post(
            payload['retry_url'],
            {'retry_token': payload['retry_token'], 'message_id': payload['message_id'], 'files': self.file()},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.json()['failed_indexes'], [])
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.version, version)
        self.assertEqual(self.ticket.messages.count(), 1)
        self.assertEqual(self.ticket.attachments.filter(scan_status='approved').count(), 1)
        replay = self.client.post(
            payload['retry_url'],
            {'retry_token': payload['retry_token'], 'message_id': payload['message_id'], 'files': self.file()},
        )
        self.assertEqual(replay.status_code, 403)

    def test_reminders_are_once_per_cycle_and_skip_the_solution_start(self):
        CasePolicy.objects.update_or_create(
            pk=1, defaults={'solution_timeout_hours': 72, 'reminder_stage2_days': 2, 'reminder_stage3_days': 1}
        )
        start = timezone.now() - timedelta(days=2)
        with patch('tickets.workflow.timezone.now', return_value=start):
            add_message(self.staff, self.ticket.pk, 'Try the proposed fix', 'public', next_status='solution_given')
        self.assertEqual(workflow.queue_solution_reminders(), 2)
        self.assertEqual(workflow.queue_solution_reminders(), 0)
        self.assertEqual(self.ticket.events.filter(kind__startswith='reminder_stage').count(), 2)
        self.ticket.refresh_from_db()
        first_cycle = self.ticket.solution_cycle
        with patch('tickets.workflow.timezone.now', return_value=start):
            add_message(self.staff, self.ticket.pk, 'Replacement solution', 'public', next_status='solution_given')
        self.ticket.refresh_from_db()
        self.assertNotEqual(self.ticket.solution_cycle, first_cycle)
        CasePolicy.objects.filter(pk=1).update(reminder_stage2_days=3)
        self.assertEqual(workflow.queue_solution_reminders(), 1)
        self.assertEqual(self.ticket.events.filter(kind='reminder_stage2').count(), 1)

    def test_customer_response_cancels_reminder_cycle(self):
        CasePolicy.objects.update_or_create(
            pk=1, defaults={'solution_timeout_hours': 72, 'reminder_stage2_days': 2, 'reminder_stage3_days': 1}
        )
        with patch('tickets.workflow.timezone.now', return_value=timezone.now() - timedelta(days=2)):
            add_message(self.staff, self.ticket.pk, 'Try the fix', 'public', next_status='solution_given')
        add_message(self.customer, self.ticket.pk, 'It did not work', 'public')
        self.assertEqual(workflow.queue_solution_reminders(), 0)
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.solution_cycle)

    def test_staff_followup_preserves_existing_solution_deadline(self):
        CasePolicy.objects.update_or_create(pk=1, defaults={'solution_timeout_hours': 72})
        with patch('tickets.workflow.timezone.now', return_value=timezone.now() - timedelta(days=1)):
            add_message(self.staff, self.ticket.pk, 'Try the fix', 'public', next_status='solution_given')
        self.ticket.refresh_from_db()
        original = (self.ticket.solution_cycle, self.ticket.solution_expires_at, self.ticket.resolved_at)
        for action in (None, 'keep'):
            with self.subTest(action=action):
                add_message(self.staff, self.ticket.pk, 'Additional explanation', 'public', next_status=action)
                self.ticket.refresh_from_db()
                self.assertEqual(
                    (self.ticket.solution_cycle, self.ticket.solution_expires_at, self.ticket.resolved_at), original
                )

    def test_legacy_solution_gets_a_cycle_without_changing_its_deadline(self):
        CasePolicy.objects.update_or_create(
            pk=1, defaults={'solution_timeout_hours': 72, 'reminder_stage2_days': 2, 'reminder_stage3_days': 0}
        )
        now = timezone.now()
        start, deadline = now - timedelta(days=2), now + timedelta(days=1)
        Ticket.objects.filter(pk=self.ticket.pk).update(
            status=Ticket.Status.SOLUTION_GIVEN, resolved_at=start, solution_expires_at=deadline, solution_cycle=None
        )
        self.assertEqual(workflow.queue_solution_reminders(now), 1)
        self.ticket.refresh_from_db()
        self.assertIsNotNone(self.ticket.solution_cycle)
        self.assertEqual((self.ticket.resolved_at, self.ticket.solution_expires_at), (start, deadline))
        self.assertEqual(workflow.queue_solution_reminders(now), 0)

    def failed_upload(self):
        with patch('tickets.attachments.write_private_file', side_effect=OSError):
            response = self.client.post(
                reverse('message_create', args=[self.ticket.pk]),
                {'body': 'Evidence', 'visibility': 'public', 'files': self.file()},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
        return response.json()

    def test_upload_retry_rejects_other_content_actor_and_ticket(self):
        payload = self.failed_upload()
        response = self.client.post(
            payload['retry_url'], {'retry_token': payload['retry_token'], 'files': self.file(data=b'Changed')}
        )
        self.assertEqual(response.status_code, 403)
        self.client.force_login(self.staff)
        response = self.client.post(payload['retry_url'], {'retry_token': payload['retry_token'], 'files': self.file()})
        self.assertEqual(response.status_code, 403)
        self.client.force_login(self.customer)
        response = self.client.post(
            reverse('attachment_upload', args=[self.ticket.pk + 1]),
            {'retry_token': payload['retry_token'], 'files': self.file()},
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.ticket.attachments.filter(scan_status='approved').exists())

    def test_upload_retry_revalidates_changed_policy_without_another_message(self):
        payload = self.failed_upload()
        Ticket.objects.filter(pk=self.ticket.pk).update(upload_policy_override={'allowed_types': ['pdf']})
        response = self.client.post(
            payload['retry_url'],
            {'retry_token': payload['retry_token'], 'files': self.file()},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.json()['failed_indexes'], [0])
        self.assertFalse(self.ticket.attachments.filter(scan_status='approved').exists())
        self.assertEqual(self.ticket.messages.count(), 1)
