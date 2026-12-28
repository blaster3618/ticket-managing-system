import os
from pathlib import Path
import tempfile
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import ActivityLog, Company, User
from mail_integration.configuration import read_configuration, save_configuration
from tickets.models import Attachment, Ticket


class DatabaseSettingsTests(TestCase):
    def setUp(self):
        self.url = reverse('database_settings')
        self.user = User.objects.create_user('operator', password='test-password', must_change_password=False)

    def test_database_requires_an_active_superuser_for_every_action(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        for action in ('backup', 'download', 'restore'):
            self.assertEqual(self.client.post(self.url, {'action': action}).status_code, 403)

    def test_admin_can_check_database_without_exposing_credentials(self):
        self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, 'Database and backups')
        self.assertContains(response, 'Connected')
        self.assertContains(response, 'Cases')
        self.assertContains(response, 'Users')
        self.assertNotContains(response, self.user.password)
        self.assertIn('no-store', response['Cache-Control'])


@skipUnless(
    connection.vendor == 'postgresql' and os.environ.get('PORTAL_TEST_BACKUP_KEYS'),
    'Requires disposable PostgreSQL, age and test keys.',
)
class DatabaseRecoveryTests(TransactionTestCase):
    def setUp(self):
        self.url = reverse('database_settings')
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.files = self.root / 'private-attachments'
        self.files.mkdir()
        keys = Path(os.environ['PORTAL_TEST_BACKUP_KEYS'])
        self.identity = keys / 'test-identity.txt'
        self.enterContext(
            patch.dict(
                os.environ,
                PGDATABASE=connection.settings_dict['NAME'],
                PORTAL_BACKUP_RECIPIENTS=str(keys / 'test-recipient.txt'),
                PRIVATE_ATTACHMENT_ROOT=str(self.files),
            )
        )
        self.enterContext(
            override_settings(
                BASE_DIR=self.root,
                PRIVATE_ATTACHMENT_ROOT=self.files,
                MAIL_CONFIGURATION_FILE=self.root / '.local/mail-settings.json',
                MIDDLEWARE=['config.maintenance.MaintenanceMiddleware', *settings.MIDDLEWARE],
            )
        )
        self.user = User.objects.create_superuser('operator', password='test-password', must_change_password=False)
        self.client.force_login(self.user)
        Company.objects.create(name='Original group')

    def test_encrypted_backup_and_download(self):
        response = self.client.post(self.url, {'action': 'backup'}, secure=True)
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        (archive,) = self.root.rglob('*.age')
        self.assertTrue(archive.with_suffix('.json').exists())
        self.assertTrue(archive.read_bytes().startswith(b'age-encryption.org/'))
        self.assertContains(self.client.get(self.url, secure=True), archive.name)
        download = self.client.post(self.url, {'action': 'download', 'archive': archive.name}, secure=True)
        self.assertEqual(b''.join(download.streaming_content), archive.read_bytes())
        for name in ('../' + archive.name, 'backup-identity.txt', 'missing.age'):
            self.assertEqual(self.client.post(self.url, {'action': 'download', 'archive': name}).status_code, 404)
        archive.write_bytes(b'broken')
        self.assertEqual(self.client.post(self.url, {'action': 'download', 'archive': archive.name}).status_code, 404)

    def restore(self, name, **changes):
        data = {
            'action': 'restore',
            'archive': name,
            'confirmation': 'RESTORE',
            'current_password': 'test-password',
            'identity': SimpleUploadedFile('identity.txt', self.identity.read_bytes()),
            **changes,
        }
        return self.client.post(self.url, data, secure=True)

    def test_restore_replaces_data_recovers_attachments_and_signs_everyone_out(self):
        group = Company.objects.get()
        ticket = Ticket.objects.create(
            requester=self.user,
            created_by=self.user,
            company=group,
            entity=group.entities.get(),
            subject='Printer\tproblem',
            scenario='Line 1\nLine 2',
            issue_date='2026-01-01',
            requester_priority='normal',
            contact_details={'email': 'example@example.org'},
        )
        file = self.files / ('a' * 32)
        file.write_bytes(b'original')
        Attachment.objects.create(
            ticket=ticket,
            uploader=self.user,
            storage_key=file.name,
            size=8,
            original_filename='original.txt',
            scan_status='approved',
        )
        save_configuration({'PORTAL_MAIL_ENABLED': True})
        self.client.post(self.url, {'action': 'backup'}, secure=True)
        (archive,) = self.root.rglob('*.age')
        page = self.client.get(self.url, {'restore': archive.name}, secure=True)
        self.assertContains(page, 'Restore database')
        self.assertNotContains(page, 'This field is required')
        Attachment.objects.all().delete()
        file.unlink()
        Ticket.objects.update(subject='After backup')
        Company.objects.create(name='New group')
        response = self.restore(archive.name)
        self.assertRedirects(response, reverse('login'), fetch_redirect_response=False)
        self.assertEqual(Ticket.objects.get().subject, ticket.subject)
        self.assertEqual(Company.objects.get().name, group.name)
        self.assertEqual(file.read_bytes(), b'original')
        self.assertFalse(Session.objects.exists())
        self.assertTrue(ActivityLog.objects.filter(action='database_restore', outcome='success').exists())
        self.assertFalse(read_configuration()[0]['PORTAL_MAIL_ENABLED'])
        self.assertEqual(len(list(self.root.rglob('*.age'))), 2)
        self.assertEqual(Company.objects.create(name='After restore').entities.count(), 1)

    def test_restore_requires_confirmation_current_password_and_matching_key(self):
        self.client.post(self.url, {'action': 'backup'}, secure=True)
        (archive,) = self.root.rglob('*.age')
        Company.objects.create(name='Must survive')
        self.assertEqual(self.client.get(self.url, {'restore': archive.name}).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'action': 'restore', 'archive': archive.name}).status_code, 403)
        for invalid in [
            {'confirmation': 'yes'},
            {'current_password': 'wrong'},
            {'identity': SimpleUploadedFile('wrong.txt', b'not an identity')},
        ]:
            self.assertEqual(self.restore(archive.name, **invalid).status_code, 200)
        self.assertEqual(Company.objects.count(), 2)
        self.assertEqual(len(list(self.root.rglob('*.age'))), 1)

    def test_uploaded_archive_restores_after_local_copy_is_gone(self):
        self.client.post(self.url, {'action': 'backup'}, secure=True)
        (archive,) = self.root.rglob('*.age')
        uploaded = SimpleUploadedFile('saved.age', archive.read_bytes())
        archive.unlink()
        Company.objects.create(name='New group')
        response = self.restore('upload', backup=uploaded)
        self.assertRedirects(response, reverse('login'), fetch_redirect_response=False)
        self.assertEqual(Company.objects.get().name, 'Original group')

    def test_file_conflict_rolls_back_tables_sequences_and_sessions(self):
        file = self.files / ('b' * 32)
        file.write_bytes(b'original')
        self.client.post(self.url, {'action': 'backup'}, secure=True)
        (archive,) = self.root.rglob('*.age')
        new = Company.objects.create(name='Keep this group')
        file.write_bytes(b'different')
        response = self.restore(archive.name)
        self.assertContains(response, 'Restore failed')
        self.assertTrue(Company.objects.filter(pk=new.pk, name=new.name).exists())
        self.assertEqual(file.read_bytes(), b'different')
        self.assertTrue(Session.objects.filter(session_key=self.client.session.session_key).exists())
        self.assertGreater(Company.objects.create(name='Another group').pk, new.pk)
        self.assertEqual(len(list(self.root.rglob('*.age'))), 2)
