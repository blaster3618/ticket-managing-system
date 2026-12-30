import os
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Company, User
from ..attachments import private_path, upload_attachment
from ..management.commands.cleanup_attachments import Command as CleanupAttachments
from ..models import CasePolicy, Category, Component, Ticket
from ..workflow import add_message, close_duplicate, create_ticket, delete_choice, save_component


class CaseRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.support = User.objects.create_user('regression-support', is_superuser=True, must_change_password=False)
        cls.customer = User.objects.create_user(
            'regression-customer',
            first_name='Customer',
            company=Company.objects.create(name='Regression customer'),
            must_change_password=False,
        )
        cls.ticket = create_ticket(
            cls.support,
            cls.customer,
            'Regression case',
            Component.objects.filter(active=True).first(),
            'Problem',
            '',
            '',
            None,
            'normal',
        )

    def setUp(self):
        self.client.force_login(self.support)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = self.settings(PRIVATE_ATTACHMENT_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def upload(self, data=b'Example', message_id=None):
        return upload_attachment(
            self.support, self.ticket.pk, message_id, SimpleUploadedFile('example.txt', data, content_type='text/plain')
        )

    def set_upload_policy(self, **values):
        self.ticket.upload_policy_override = values
        self.ticket.save(update_fields=['upload_policy_override'])

    def test_cleanup_only_removes_old_unreferenced_private_files(self):
        approved, pending, failed = self.upload(), self.upload(), self.upload()
        old = timezone.now() - timedelta(days=2)
        for item, status in [(pending, 'pending'), (failed, 'storage_failed')]:
            item.created_at = old
            item.scan_status = status
            item.save()
        root = private_path(approved.storage_key).parent.resolve()
        orphan = root / ('a' * 32)
        recent = root / ('b' * 32)
        other = root / 'unrelated'
        for path in (orphan, other, recent):
            path.write_bytes(b'sample')
        for path in root.iterdir():
            if path != recent:
                os.utime(path, (old.timestamp(), old.timestamp()))
        expected = set(root.iterdir()) - {orphan}
        with self.settings(PRIVATE_ATTACHMENT_ROOT=root):
            CleanupAttachments(stdout=StringIO()).cleanup()
        self.assertEqual(set(root.iterdir()), expected)
        pending.refresh_from_db()
        self.assertEqual(pending.scan_status, 'scan_failed')

    def test_cleanup_skips_hard_linked_attachment_files(self):
        root = private_path('a' * 32).parent.resolve()
        other = root / 'unrelated'
        other.write_bytes(b'sample')
        linked = root / ('c' * 32)
        try:
            os.link(other, linked)
        except PermissionError:
            self.skipTest('Creating hard links requires additional permissions on this host.')
        os.utime(other, (1, 1))
        with self.settings(PRIVATE_ATTACHMENT_ROOT=root):
            CleanupAttachments(stdout=StringIO()).cleanup()
        self.assertTrue(linked.exists())

    def test_cleanup_refuses_to_scan_unsafe_storage(self):
        for root in [Path('relative'), Path.cwd().anchor, settings.BASE_DIR]:
            with self.subTest(root=root), self.settings(PRIVATE_ATTACHMENT_ROOT=root), self.assertRaises(CommandError):
                CleanupAttachments(stdout=StringIO()).cleanup()

    def test_cleanup_skips_linked_attachment_files_and_roots(self):
        base = private_path('a' * 32).parent.resolve()
        files = base / 'files'
        files.mkdir()
        external = base / 'outside'
        external.write_bytes(b'sample')
        linked = files / ('a' * 32)
        alias = base / 'alias'
        try:
            linked.symlink_to(external)
            alias.symlink_to(files, target_is_directory=True)
        except OSError:
            self.skipTest('Creating symlinks requires additional permissions on this host.')
        os.utime(external, (1, 1))
        with self.settings(PRIVATE_ATTACHMENT_ROOT=files):
            CleanupAttachments(stdout=StringIO()).cleanup()
        self.assertTrue(linked.is_symlink())
        with self.settings(PRIVATE_ATTACHMENT_ROOT=alias), self.assertRaises(CommandError):
            CleanupAttachments(stdout=StringIO()).cleanup()
        self.assertTrue(external.exists())

    def test_separate_case_upload_batches_do_not_share_a_file_count(self):
        self.set_upload_policy(max_files=1)
        for index in range(2):
            response = self.client.post(
                reverse('message_create', args=[self.ticket.pk]),
                {
                    'body': f'Batch {index}',
                    'visibility': 'public',
                    'next_status': 'pending_customer',
                    'files': SimpleUploadedFile(f'file-{index}.txt', b'Example', content_type='text/plain'),
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
            self.assertEqual(response.json()['failed_indexes'], [])
        self.assertEqual(self.ticket.attachments.filter(scan_status='approved').count(), 2)

    def test_case_upload_request_still_enforces_batch_count_and_size(self):
        for policy, files in [
            ({'max_files': 1}, [b'first', b'second']),
            ({'max_batch_mb': 1}, [b'a' * 600_000, b'b' * 600_000]),
        ]:
            with self.subTest(policy=policy):
                self.set_upload_policy(**policy)
                response = self.client.post(
                    reverse('message_create', args=[self.ticket.pk]),
                    {
                        'body': 'Batch upload',
                        'visibility': 'public',
                        'next_status': 'pending_customer',
                        'files': [SimpleUploadedFile('example.txt', data, content_type='text/plain') for data in files],
                    },
                    HTTP_X_REQUESTED_WITH='XMLHttpRequest',
                )
                self.assertEqual(response.json()['failed_indexes'], [0, 1])
                self.assertFalse(self.ticket.attachments.exists())

    def test_message_uploads_keep_the_cumulative_message_limit(self):
        self.set_upload_policy(max_files=1)
        message = add_message(self.support, self.ticket.pk, 'Update', 'public', next_status='pending_customer')
        self.upload(message_id=message.pk)
        with self.assertRaises(ValidationError):
            self.upload(message_id=message.pk)
        self.assertEqual(message.attachments.count(), 1)

    def test_message_uploads_keep_the_cumulative_message_size_limit(self):
        self.set_upload_policy(max_batch_mb=1)
        message = add_message(self.support, self.ticket.pk, 'Update', 'public', next_status='pending_customer')
        self.upload(b'a' * 600_000, message.pk)
        with self.assertRaises(ValidationError):
            self.upload(b'b' * 600_000, message.pk)
        self.assertEqual(message.attachments.count(), 1)

    def test_case_storage_quota_covers_separate_batches(self):
        self.set_upload_policy(max_files=1, max_case_mb=1)
        first = add_message(self.support, self.ticket.pk, 'First upload', 'public', next_status='pending_customer')
        self.upload(b'a' * 600_000, first.pk)
        second = add_message(self.support, self.ticket.pk, 'Second upload', 'public', next_status='pending_customer')
        with self.assertRaisesMessage(ValidationError, 'storage quota'):
            self.upload(b'b' * 600_000, second.pk)
        self.assertEqual(self.ticket.attachments.count(), 1)

    def test_last_active_fallback_cannot_be_deleted(self):
        fallback = Component.objects.get(is_fallback=True, active=True)
        Component.objects.create(name='Inactive fallback', is_fallback=True, active=False)
        with self.assertRaises(ValidationError):
            delete_choice(self.support, fallback.pk)
        self.assertTrue(Component.objects.filter(pk=fallback.pk, active=True).exists())

    def test_deleting_one_fallback_preserves_the_other_and_case_label(self):
        fallback = Component.objects.get(is_fallback=True, active=True)
        replacement = Component.objects.create(name='Second fallback', is_fallback=True)
        Ticket.objects.filter(pk=self.ticket.pk).update(component=fallback)
        delete_choice(self.support, fallback.pk)
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.component_id)
        self.assertEqual(self.ticket.component_label, fallback.name)
        with self.assertRaises(ValidationError):
            save_component(self.support, replacement.pk, active=False)
        self.assertTrue(Component.objects.get(pk=replacement.pk).active)

    def test_choice_deleted_after_view_lookup_returns_conflict(self):
        for model, route in [(Component, 'component_remove'), (Category, 'category_remove')]:
            with self.subTest(model=model):
                choice = model.objects.create(name='Deleted concurrently')

                def concurrent_delete(actor, choice_id, **kwargs):
                    model.objects.filter(pk=choice_id).delete()
                    return delete_choice(actor, choice_id, **kwargs)

                with patch('tickets.workflow.delete_choice', side_effect=concurrent_delete):
                    response = self.client.post(reverse(route, args=[choice.pk]))
                self.assertEqual(response.status_code, 409)
                settings_route = 'category_settings' if model is Category else 'component_settings'
                self.assertContains(response, reverse(settings_route), status_code=409)

    def test_archived_case_cannot_be_closed_as_duplicate(self):
        original = create_ticket(
            self.support, self.customer, 'Original case', self.ticket.component, 'Problem', '', '', None, 'normal'
        )
        Ticket.objects.filter(pk=self.ticket.pk).update(archived_at=timezone.now())
        message_count, event_count = self.ticket.messages.count(), self.ticket.events.count()
        with self.assertRaises(ValidationError):
            close_duplicate(self.support, self.ticket.pk, self.ticket.version, original.pk, 'Duplicate')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.PENDING_SUPPORT)
        self.assertIsNone(self.ticket.duplicate_of_id)
        self.assertEqual(self.ticket.messages.count(), message_count)
        self.assertEqual(self.ticket.events.count(), event_count)

    def test_missing_duplicate_source_is_a_validation_error(self):
        with self.assertRaises(ValidationError):
            close_duplicate(self.support, self.ticket.pk + 10000, 1, self.ticket.pk, 'Duplicate')

    def expire_solution(self):
        CasePolicy.objects.update_or_create(pk=1, defaults={'solution_timeout_hours': 1})
        Ticket.objects.filter(pk=self.ticket.pk).update(
            status=Ticket.Status.SOLUTION_GIVEN, solution_expires_at=timezone.now() - timedelta(seconds=1)
        )

    def run_deadline_worker(self):
        # SQLite has no advisory locks; retain the real worker and database mutations.
        if connection.vendor == 'sqlite':
            connection.ensure_connection()
            for name in [
                'pg_try_advisory_lock',
                'pg_advisory_unlock',
                'pg_try_advisory_lock_shared',
                'pg_advisory_unlock_shared',
            ]:
                connection.connection.create_function(name, 1, lambda key: True)
        # A worker process owns its connection; this test owns an outer transaction.
        with patch('mail_integration.management.commands.process_mail.close_old_connections'):
            call_command('process_mail', deadlines_only=True, stdout=StringIO())

    def test_viewing_cases_does_not_close_expired_solutions(self):
        for route, args in [('home', []), ('ticket_detail', [self.ticket.pk])]:
            with self.subTest(route=route):
                self.expire_solution()
                response = self.client.get(reverse(route, args=args))
                self.assertEqual(response.status_code, 200)
                self.ticket.refresh_from_db()
                self.assertEqual(self.ticket.status, Ticket.Status.SOLUTION_GIVEN)
                self.assertFalse(self.ticket.events.filter(kind='auto_closed').exists())

    def test_deadline_worker_closes_expired_case_without_a_page_visit(self):
        self.expire_solution()
        with (
            patch(
                'mail_integration.management.commands.process_mail.poll_inboxes',
                side_effect=AssertionError('Deadline worker must not read email'),
            ),
            patch(
                'mail_integration.management.commands.process_mail.process_outbox',
                side_effect=AssertionError('Deadline worker must not send email'),
            ),
        ):
            self.run_deadline_worker()
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.CLOSED_WITHOUT_RESPONSE)
        self.assertIsNotNone(self.ticket.closed_at)
        event = self.ticket.events.get(kind='auto_closed')
        self.assertIn('solution_expires_at', event.before)
        self.assertEqual(self.ticket.events.filter(kind='auto_closed').count(), 1)
        self.run_deadline_worker()
        self.assertEqual(self.ticket.events.filter(kind='auto_closed').count(), 1)

    def test_customer_reply_cancels_deadline_before_worker_runs(self):
        self.expire_solution()
        add_message(self.customer, self.ticket.pk, 'The problem remains', 'public')
        self.run_deadline_worker()
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.PENDING_SUPPORT)
        self.assertIsNone(self.ticket.solution_expires_at)
        self.assertIsNone(self.ticket.closed_at)
        self.assertFalse(self.ticket.events.filter(kind='auto_closed').exists())
