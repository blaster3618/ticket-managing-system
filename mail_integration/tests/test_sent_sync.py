from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from ..models import OutboundMail
from ..sent_sync import process_sent_sync


class SentMailbox:
    def __init__(self, existing=False):
        self.existing = existing
        self.appended = []
        self.closed = False

    def select(self, folder, readonly=False):
        self.folder, self.readonly = folder, readonly
        return 'OK', [b'']

    def uid(self, command, *args):
        if command == 'search':
            return 'OK', [b'1'] if self.existing else [b'']
        raise AssertionError(command)

    def append(self, folder, flags, date_time, raw):
        self.appended.append((folder, flags, date_time, raw))
        return 'OK', [b'APPENDED']

    def logout(self):
        self.closed = True

    def shutdown(self):
        self.closed = True


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_IMAP_HOST='imap.example.com', MAIL_IMAP_PORT=993,
    MAIL_IMAP_SECURITY='ssl', MAIL_IMAP_USER='support@example.com',
    MAIL_IMAP_PASSWORD='secret', MAIL_IMAP_OAUTH2_TOKEN='', MAIL_IMAP_FOLDER='INBOX',
    MAIL_SENT_FOLDER='Sent',
)
class SentSyncTests(TestCase):
    def row(self, **values):
        defaults = dict(
            dedup_key='sent-sync', kind='reply', recipient='customer@example.com',
            subject='Case update', body='A private update',
            rfc_message_id='<sent-sync@example.com>', status='sent',
            raw_mime=b'Subject: Case update\r\n\r\nA private update',
        )
        defaults.update(values)
        return OutboundMail.objects.create(**defaults)

    def test_append_uses_original_bytes_and_purges_them_after_sync(self):
        mailbox = SentMailbox()
        row = self.row()
        with patch('mail_integration.sent_sync.open_inbox', return_value=mailbox):
            self.assertEqual(process_sent_sync(), 1)
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, 'synced')
        self.assertEqual(bytes(row.raw_mime), b'')
        self.assertEqual(mailbox.appended[0][0], 'Sent')
        self.assertEqual(mailbox.appended[0][3], b'Subject: Case update\r\n\r\nA private update')
        self.assertTrue(mailbox.closed)

    def test_existing_message_id_is_idempotent_and_does_not_append(self):
        mailbox = SentMailbox(existing=True)
        row = self.row(dedup_key='sent-existing')
        with patch('mail_integration.sent_sync.open_inbox', return_value=mailbox):
            self.assertEqual(process_sent_sync(), 1)
            self.assertEqual(process_sent_sync(), 0)
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, 'synced')
        self.assertFalse(mailbox.appended)

    def test_expiry_purges_mime_without_opening_mailbox(self):
        for kind in ['reset', 'verify', 'welcome', 'email_change', 'email_alert']:
            with self.subTest(kind=kind):
                row = self.row(dedup_key=f'sent-expired-{kind}', kind=kind,
                    rfc_message_id=f'<sent-expired-{kind}@example.com>',
                    expires_at=timezone.now() - timedelta(seconds=1))
                with patch('mail_integration.sent_sync.open_inbox') as open_mailbox:
                    self.assertEqual(process_sent_sync(), 0)
                row.refresh_from_db()
                self.assertEqual(row.sent_sync_status, 'expired')
                self.assertEqual(bytes(row.raw_mime), b'')
                open_mailbox.assert_not_called()

    @override_settings(PORTAL_MAIL_ENABLED=False)
    def test_email_change_expiry_purges_mime_even_when_mail_is_disabled(self):
        row = self.row(kind='email_change', expires_at=timezone.now() - timedelta(seconds=1))
        with patch('mail_integration.sent_sync.open_inbox') as open_mailbox:
            self.assertEqual(process_sent_sync(), 0)
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, 'expired')
        self.assertEqual(bytes(row.raw_mime), b'')
        open_mailbox.assert_not_called()

    def test_search_failure_never_appends_a_possible_duplicate(self):
        class BrokenSearch(SentMailbox):
            def uid(self, command, *args):
                return 'NO', [b'not available']

        mailbox = BrokenSearch()
        row = self.row(dedup_key='sent-search-failed')
        with patch('mail_integration.sent_sync.open_inbox', return_value=mailbox):
            self.assertEqual(process_sent_sync(), 0)
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, 'failed')
        self.assertFalse(mailbox.appended)

    def test_malformed_search_response_never_appends_a_possible_duplicate(self):
        row = self.row()
        mailbox = SentMailbox()
        for response in [[None], [b'invalid'], []]:
            with self.subTest(response=response):
                OutboundMail.objects.filter(pk=row.pk).update(sent_sync_next_attempt_at=timezone.now())
                with patch('mail_integration.sent_sync.open_inbox', return_value=mailbox), \
                     patch.object(mailbox, 'uid', return_value=('OK', response)):
                    self.assertEqual(process_sent_sync(), 0)
                row.refresh_from_db()
                self.assertEqual(row.sent_sync_status, 'failed')
                self.assertTrue(row.raw_mime)
                self.assertFalse(mailbox.appended)

    def test_failed_append_retries_archival_without_smtp(self):
        row = self.row()
        mailbox = SentMailbox()
        original = bytes(row.raw_mime)
        with patch('mail_integration.transport.send', side_effect=AssertionError('Must not resend')), \
             patch('mail_integration.sent_sync.open_inbox', return_value=mailbox):
            with patch.object(mailbox, 'append', side_effect=OSError('private mailbox detail')):
                self.assertEqual(process_sent_sync(), 0)
            row.refresh_from_db()
            self.assertEqual(row.status, 'sent')
            self.assertEqual(row.sent_sync_status, 'failed')
            self.assertEqual(bytes(row.raw_mime), original)
            self.assertNotIn('private', row.sent_sync_error)
            self.assertGreater(row.sent_sync_next_attempt_at, timezone.now())
            self.assertEqual(process_sent_sync(), 0)
            OutboundMail.objects.filter(pk=row.pk).update(sent_sync_next_attempt_at=timezone.now())
            self.assertEqual(process_sent_sync(), 1)
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, 'synced')
        self.assertEqual(row.sent_sync_attempts, 2)
        self.assertEqual(mailbox.appended[0][3], original)

    def test_interrupted_append_recovers_by_message_id_after_lease_expires(self):
        row = self.row(sent_sync_status='syncing')
        mailbox = SentMailbox(existing=True)
        with patch('mail_integration.sent_sync.open_inbox', return_value=mailbox):
            self.assertEqual(process_sent_sync(), 0)
            OutboundMail.objects.filter(pk=row.pk).update(
                sent_sync_next_attempt_at=timezone.now() - timedelta(minutes=6))
            self.assertEqual(process_sent_sync(), 1)
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, 'synced')
        self.assertFalse(mailbox.appended)

    def test_delivered_reminder_is_archived_even_after_its_deadline(self):
        row = self.row(kind='notification', expires_at=timezone.now() - timedelta(days=1))
        mailbox = SentMailbox()
        with patch('mail_integration.sent_sync.open_inbox', return_value=mailbox):
            self.assertEqual(process_sent_sync(), 1)
        row.refresh_from_db()
        self.assertEqual(row.sent_sync_status, 'synced')
        self.assertEqual(len(mailbox.appended), 1)

    def test_missing_configuration_preserves_original_mime_for_retry(self):
        row = self.row()
        for config in [{'MAIL_IMAP_HOST': ''}, {'MAIL_IMAP_USER': ''},
                       {'MAIL_IMAP_PASSWORD': ''}, {'MAIL_SENT_FOLDER': ''}]:
            with self.subTest(config=config), override_settings(**config):
                OutboundMail.objects.filter(pk=row.pk).update(sent_sync_next_attempt_at=timezone.now())
                with patch('mail_integration.sent_sync.open_inbox', side_effect=AssertionError('Not configured')):
                    self.assertEqual(process_sent_sync(), 0)
                row.refresh_from_db()
                self.assertEqual(row.status, 'sent')
                self.assertEqual(row.sent_sync_status, 'failed')
                self.assertEqual(row.sent_sync_attempts, 0)
                self.assertTrue(row.raw_mime)
                self.assertGreater(row.sent_sync_next_attempt_at, timezone.now())
