from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core import signing
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase
from django.urls import reverse

from mail_integration.models import InboundMail, OutboundMail
from tickets.attachments import download_attachment, upload_attachment
from tickets.models import Component, Ticket
from tickets.workflow import create_ticket, delete_ticket
from ..forms import ProfileForm
from ..models import ActivityLog, Company, User


class AuditWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('audit-admin', is_superuser=True, must_change_password=False)
        cls.customer = User.objects.create_user(
            'audit-customer',
            first_name='Original',
            email='audit@example.com',
            company=Company.objects.create(name='Audit customer'),
            must_change_password=False,
        )
        cls.ticket = create_ticket(
            cls.admin,
            cls.customer,
            'Private issue subject',
            Component.objects.filter(active=True).first(),
            'Private issue body',
            '',
            '',
            None,
            'normal',
        )

    def test_profile_logs_original_and_changed_values_only(self):
        self.client.force_login(self.customer)
        data = {field: getattr(self.customer, field) for field in ProfileForm.Meta.fields}
        data.update(first_name='Edited', password='Do not record this')
        response = self.client.post(reverse('profile_settings'), data)
        self.assertEqual(response.status_code, 302)
        entry = ActivityLog.objects.get(action='profile_updated')
        self.assertEqual(entry.actor_id, self.customer.pk)
        self.assertEqual(entry.details, {'before': {'first_name': 'Original'}, 'after': {'first_name': 'Edited'}})

    def test_file_outcomes_and_permitted_access_are_logged_without_contents(self):
        with TemporaryDirectory() as directory, self.settings(PRIVATE_ATTACHMENT_ROOT=directory):
            item = upload_attachment(
                self.admin,
                self.ticket.pk,
                None,
                SimpleUploadedFile('example.txt', b'Private file contents', content_type='text/plain'),
            )
            entry = ActivityLog.objects.get(action='file_uploaded')
            self.assertEqual(entry.actor_id, self.admin.pk)
            self.assertEqual(entry.details, {'filename': 'example.txt', 'size': 21, 'status': 'approved'})
            response = download_attachment(self.customer, item.pk)
            # No HTTP request ended; keep TestCase's database transaction open.
            response.file_to_stream.close()
            response = download_attachment(self.admin, item.pk, preview=True)
            response.file_to_stream.close()
            self.assertEqual(ActivityLog.objects.get(action='file_downloaded').actor_id, self.customer.pk)
            self.assertEqual(ActivityLog.objects.get(action='file_previewed').actor_id, self.admin.pk)
            outsider = User.objects.create_user('audit-outsider')
            with self.assertRaises(Http404):
                download_attachment(outsider, item.pk)
            self.assertEqual(ActivityLog.objects.filter(action='file_downloaded').count(), 1)
            with patch('tickets.attachments.write_private_file', side_effect=OSError):
                failed = upload_attachment(
                    self.admin,
                    self.ticket.pk,
                    None,
                    SimpleUploadedFile('failed.txt', b'Private file contents', content_type='text/plain'),
                )
            entry = ActivityLog.objects.get(action='file_upload_failed')
            self.assertEqual(entry.outcome, 'failure')
            self.assertEqual(entry.details['status'], failed.scan_status)
            self.assertNotIn('Private file contents', str(entry.details))

    def test_case_deletion_keeps_only_a_reference_and_requires_confirmation(self):
        with self.assertRaises(ValidationError):
            delete_ticket(self.admin, self.ticket.pk, self.ticket.version, 'wrong')
        self.assertFalse(ActivityLog.objects.filter(action='case_deleted').exists())
        reference, ticket_id = self.ticket.reference, self.ticket.pk
        delete_ticket(self.admin, ticket_id, self.ticket.version, reference)
        self.assertFalse(Ticket.objects.filter(pk=ticket_id).exists())
        entry = ActivityLog.objects.get(action='case_deleted')
        self.assertEqual(entry.actor_id, self.admin.pk)
        self.assertEqual(entry.details, {'reference': reference})

    def test_email_verification_does_not_store_link_or_token(self):
        self.client.force_login(self.customer)
        token = signing.dumps({'user': self.customer.pk, 'email': self.customer.email}, salt='email-verification')
        response = self.client.post(reverse('verify_email', args=[token]))
        self.assertEqual(response.status_code, 302)
        entry = ActivityLog.objects.get(action='email_verified')
        self.assertEqual(entry.actor_id, self.customer.pk)
        self.assertEqual(entry.details, {})

    def test_mail_reject_and_retry_only_log_successful_changes(self):
        self.client.force_login(self.admin)
        incoming = InboundMail.objects.create(
            dedup_key='audit-incoming',
            sender='sender@example.com',
            subject='Private email subject',
            body='Private email body',
        )
        for _ in range(2):
            response = self.client.post(reverse('review_email', args=[incoming.pk]), {'action': 'reject'})
            self.assertEqual(response.status_code, 302)
        self.assertEqual(ActivityLog.objects.filter(action='email_rejected').count(), 1)
        self.assertEqual(ActivityLog.objects.get(action='email_rejected').details, {})
        outgoing = OutboundMail.objects.create(
            dedup_key='audit-outgoing',
            user=self.customer,
            kind='verify',
            recipient=self.customer.email,
            subject='Verify email',
            body='Secret verification link',
            rfc_message_id='<audit-outgoing@example.com>',
            status='failed',
        )
        url = reverse('retry_email', args=[outgoing.pk])
        self.client.post(url, {})
        self.assertFalse(ActivityLog.objects.filter(action='email_retried').exists())
        self.client.post(url, {'confirm': 'yes'})
        entry = ActivityLog.objects.get(action='email_retried')
        self.assertEqual(entry.details, {'before': {'status': 'failed'}, 'after': {'status': 'pending'}})
