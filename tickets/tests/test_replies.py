from datetime import timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import Ticket
from ..forms import MessageForm


class TicketAgeTests(SimpleTestCase):
    def test_age_uses_fractional_days_and_never_goes_negative(self):
        now = timezone.now()
        with patch('tickets.models.timezone.now', return_value=now):
            self.assertEqual(Ticket(created_at=now - timedelta(hours=36)).age_days, 1.5)
            self.assertEqual(Ticket(created_at=now + timedelta(hours=1)).age_days, 0)


class ReplyStatusTests(SimpleTestCase):
    def test_default_is_blank_and_requires_a_choice_for_support_replies(self):
        form = MessageForm(require_status=True)
        self.assertEqual(form['next_status'].value(), '')
        self.assertIn('<option value="" selected></option>', str(form['next_status']))
        self.assertIn('required', str(form['next_status']))
        self.assertEqual(
            list(form.fields['next_status'].choices),
            [
                ('', ''),
                ('pending_customer', 'Request customer response'),
                ('solution_given', 'Propose a solution'),
            ],
        )

    def test_removed_reply_actions_are_rejected(self):
        for action in ['', 'keep', 'waiting_third_party', 'pending_support']:
            with self.subTest(action=action):
                form = MessageForm(
                    {'body': 'Update', 'visibility': 'public', 'next_status': action}, require_status=True
                )
                self.assertFalse(form.is_valid())
                self.assertIn('next_status', form.errors)

    def test_both_reply_actions_are_valid(self):
        for action in ['pending_customer', 'solution_given']:
            with self.subTest(action=action):
                form = MessageForm(
                    {'body': 'Update', 'visibility': 'public', 'next_status': action}, require_status=True
                )
                self.assertTrue(form.is_valid(), form.errors)

    def test_other_messages_do_not_require_a_status(self):
        for visibility in ['public', 'internal']:
            with self.subTest(visibility=visibility):
                form = MessageForm({'body': 'Update', 'visibility': visibility})
                self.assertTrue(form.is_valid(), form.errors)


class ReplySubmissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from accounts.models import Company, User
        from ..models import Component
        from ..workflow import create_ticket

        cls.support = User.objects.create_user('reply-support', is_superuser=True, must_change_password=False)
        cls.customer = User.objects.create_user(
            'reply-customer',
            first_name='Customer',
            company=Company.objects.create(name='Reply customer'),
            must_change_password=False,
        )
        cls.ticket = create_ticket(
            cls.support,
            cls.customer,
            'Reply status',
            Component.objects.filter(active=True).first(),
            'Problem',
            '',
            '',
            None,
            'normal',
        )

    def test_support_reply_without_status_is_rejected_without_saving(self):
        self.client.force_login(self.support)
        count = self.ticket.messages.count()
        response = self.client.post(
            reverse('message_create', args=[self.ticket.pk]), {'body': 'Unsaved reply', 'visibility': 'public'}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('next_status', response.context['reply_form'].errors)
        self.assertEqual(self.ticket.messages.count(), count)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.PENDING_SUPPORT)

    def test_both_reply_actions_are_available_and_work_from_every_active_status(self):
        self.client.force_login(self.support)
        for status in [
            Ticket.Status.PENDING_SUPPORT,
            Ticket.Status.PENDING_CUSTOMER,
            Ticket.Status.WAITING_THIRD_PARTY,
            Ticket.Status.SOLUTION_GIVEN,
        ]:
            for action in ['pending_customer', 'solution_given']:
                with self.subTest(status=status, action=action):
                    Ticket.objects.filter(pk=self.ticket.pk).update(status=status)
                    response = self.client.get(reverse('ticket_detail', args=[self.ticket.pk]))
                    field = response.context['reply_form'].fields['next_status']
                    self.assertTrue(field.required)
                    self.assertEqual(
                        [value for value, label in field.choices], ['', 'pending_customer', 'solution_given']
                    )
                    response = self.client.post(
                        reverse('message_create', args=[self.ticket.pk]),
                        {'body': 'Support update', 'visibility': 'public', 'next_status': action},
                    )
                    self.assertEqual(response.status_code, 302)
                    self.ticket.refresh_from_db()
                    self.assertEqual(self.ticket.status, action)

    def test_upload_is_ready_without_scanner_and_download_remains_private(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.http import Http404
        from accounts.models import User
        from ..attachments import upload_attachment, download_attachment

        with (
            TemporaryDirectory() as directory,
            self.settings(PRIVATE_ATTACHMENT_ROOT=directory),
            patch('subprocess.run', side_effect=AssertionError('No scanner should run')),
        ):
            item = upload_attachment(
                self.support,
                self.ticket.pk,
                None,
                SimpleUploadedFile('example.txt', b'Example attachment', content_type='text/plain'),
            )
            self.assertEqual(item.scan_status, 'approved')
            response = download_attachment(self.customer, item.pk)
            self.assertEqual(b''.join(response.streaming_content), b'Example attachment')
            # Close the file without ending TestCase's surrounding database transaction.
            response.file_to_stream.close()
            outsider = User.objects.create_user('outsider')
            with self.assertRaises(Http404):
                download_attachment(outsider, item.pk)

    def test_upload_validation_and_storage_failures_still_block_downloads(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.core.exceptions import ValidationError
        from django.http import Http404
        from ..attachments import upload_attachment, download_attachment, retry_attachment, private_path

        with TemporaryDirectory() as directory, self.settings(PRIVATE_ATTACHMENT_ROOT=directory):
            with self.assertRaises(ValidationError):
                upload_attachment(
                    self.support,
                    self.ticket.pk,
                    None,
                    SimpleUploadedFile('fake.png', b'Not an image', content_type='image/png'),
                )
            with patch('tickets.attachments.write_private_file', side_effect=OSError):
                item = upload_attachment(
                    self.support,
                    self.ticket.pk,
                    None,
                    SimpleUploadedFile('failed.txt', b'Example', content_type='text/plain'),
                )
            self.assertEqual(item.scan_status, 'storage_failed')
            with self.assertRaises(Http404):
                download_attachment(self.customer, item.pk)
            item.scan_status = 'scan_failed'
            item.save()
            private_path(item.storage_key).write_bytes(b'partial')
            item.size = 100
            item.save()
            self.assertEqual(retry_attachment(self.support, item.pk).scan_status, 'storage_failed')

    def test_legacy_unavailable_upload_can_be_retried_without_scanning(self):
        from tempfile import TemporaryDirectory
        from django.core.files.uploadedfile import SimpleUploadedFile
        from ..attachments import upload_attachment, retry_attachment

        with TemporaryDirectory() as directory, self.settings(PRIVATE_ATTACHMENT_ROOT=directory):
            item = upload_attachment(
                self.support,
                self.ticket.pk,
                None,
                SimpleUploadedFile('example.txt', b'Example', content_type='text/plain'),
            )
            item.scan_status = 'scan_failed'
            item.save()
            self.assertEqual(retry_attachment(self.support, item.pk).scan_status, 'approved')
            item.scan_status = 'rejected'
            item.save()
            from django.core.exceptions import ValidationError

            with self.assertRaises(ValidationError):
                retry_attachment(self.support, item.pk)
