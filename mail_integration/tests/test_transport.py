"""SMTP/Sent-folder contracts using isolated mail server doubles."""

import smtplib
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.contrib.sessions.models import Session
from django.db import DatabaseError, connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from ..management.commands.process_mail import Command
from ..transport import DeliveryFailure, send
from ..models import MailWorkerState, OutboundMail


@override_settings(
    MAIL_FROM='no-reply@example.com',
    MAIL_SMTP_HOST='smtp.example.com',
    MAIL_SMTP_PORT=465,
    MAIL_SMTP_SECURITY='ssl',
    MAIL_SMTP_USER='',
    MAIL_SMTP_PASSWORD='',
    MAIL_SMTP_OAUTH2_TOKEN='',
    PORTAL_BASE_URL='https://portal.example.com',
)
class SMTPTransportTests(SimpleTestCase):
    def row(self):
        row = OutboundMail(
            recipient='first@example.com',
            cc=['second@example.com'],
            subject='Case update',
            rfc_message_id='<notice@example.com>',
            created_at=timezone.now(),
            kind='notification',
            in_reply_to='',
            body='Do not reply. Visit the portal.',
            raw_mime=b'',
            sent_sync_status='failed',
            sent_sync_error='Earlier failure',
            sent_synced_at=timezone.now(),
        )
        row.save = Mock()
        return row

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_original_mime_is_saved_before_data_and_cc_is_in_envelope(self, smtp):
        row = self.row()
        transmitted = []

        def transmit(sender, recipients, raw):
            self.assertEqual(row.raw_mime, raw)
            self.assertEqual(row.sent_sync_status, 'pending')
            self.assertEqual(row.sent_sync_error, '')
            self.assertIsNone(row.sent_synced_at)
            self.assertEqual(sender, 'no-reply@example.com')
            self.assertEqual(recipients, ['first@example.com', 'second@example.com'])
            transmitted.append(raw)
            return {}

        smtp.return_value.sendmail.side_effect = transmit
        raw = send(row)
        self.assertEqual(transmitted, [raw])
        mail = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(str(mail['To']), 'first@example.com')
        self.assertEqual(str(mail['Cc']), 'second@example.com')
        self.assertEqual(str(mail['Message-ID']), '<notice@example.com>')
        self.assertIn(b'\r\n', raw)
        self.assertEqual(mail.get_content_type(), 'multipart/alternative')

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_verification_button_preserves_private_link_and_plain_text(self, smtp):
        from html.parser import HTMLParser

        class VisibleText(HTMLParser):
            def __init__(self):
                super().__init__()
                self.text, self.links = [], []

            def handle_data(self, data):
                self.text.append(data)

            def handle_starttag(self, tag, attrs):
                if tag == 'a':
                    self.links.append(dict(attrs).get('href'))

        smtp.return_value.sendmail.return_value = {}
        url = 'https://portal.example.com/accounts/email/verify/signed-token/?a=1&b=2'
        for kind, label in [('verify', 'Activate My Account'), ('email_change', 'Verify New Email')]:
            with self.subTest(kind=kind):
                row = self.row()
                row.kind, row.cc = kind, []
                row.body = (
                    'Dear Valued User,\n\nWelcome <script>alert(1)</script>\n\n'
                    f'{url}\n\nBest Regards,\nAureus Support Team'
                )
                raw = send(row)
                mail = BytesParser(policy=policy.default).parsebytes(raw)
                self.assertEqual(mail.get_content_type(), 'multipart/alternative')
                self.assertEqual(
                    mail.get_body(preferencelist=('plain',)).get_content().replace('\r\n', '\n').strip(), row.body
                )
                html = mail.get_body(preferencelist=('html',)).get_content()
                visible = VisibleText()
                visible.feed(html)
                self.assertEqual(visible.links, [url])
                self.assertIn(label, ''.join(visible.text))
                self.assertNotIn(url, ''.join(visible.text))
                self.assertNotIn('<script>', html)
                self.assertIn('&lt;script&gt;', html)
                self.assertIn('<strong>Ticket Support</strong>', html)
                self.assertNotIn('cid:', html)
                self.assertFalse(any(part.get_content_maintype() == 'image' for part in mail.walk()))
                self.assertEqual(row.raw_mime, raw)
                self.assertEqual(smtp.return_value.sendmail.call_args.args[2], raw)

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_every_mail_kind_uses_branding_and_preserves_content_without_a_link(self, smtp):
        smtp.return_value.sendmail.return_value = {}
        for kind in [
            'verify',
            'email_change',
            'email_alert',
            'welcome',
            'reset',
            'notification',
            'failure',
            'ack',
            'reply',
        ]:
            with self.subTest(kind=kind):
                row = self.row()
                row.kind, row.cc = kind, []
                row.body = 'Private content <script>alert(1)</script>\nSecond line\n\nDo not reply.'
                mail = BytesParser(policy=policy.default).parsebytes(send(row))
                self.assertEqual(mail.get_content_type(), 'multipart/alternative')
                self.assertEqual(
                    mail.get_body(preferencelist=('plain',)).get_content().replace('\r\n', '\n').strip(), row.body
                )
                html = mail.get_body(preferencelist=('html',)).get_content()
                self.assertIn('<strong>Ticket Support</strong>', html)
                self.assertIn('&lt;script&gt;', html)
                self.assertNotIn('<a ', html)

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_actions_use_only_expected_portal_links_and_leave_other_urls_as_text(self, smtp):
        smtp.return_value.sendmail.return_value = {}
        for kind, line, label in [
            ('welcome', 'Sign in: https://portal.example.com/accounts/login/', 'Sign In'),
            ('reset', 'https://portal.example.com/accounts/reset/user/token/', 'Reset Password'),
            ('notification', 'https://portal.example.com/tickets/42/', 'View Case'),
            ('ack', 'https://portal.example.com/tickets/42/', 'View Case'),
            ('reply', 'https://portal.example.com/tickets/42/', 'View Case'),
            ('failure', 'https://portal.example.com/settings/email/', 'Review Email Delivery'),
        ]:
            with self.subTest(kind=kind):
                row = self.row()
                row.kind, row.cc, row.ticket_id = kind, [], 42
                row.body = (
                    'Username: sample\nTemporary password: x<&123456\n\n'
                    'https://untrusted.example/instructions\n'
                    f'https://portal.example.com.evil.test/tickets/42/\n\n{line}'
                )
                mail = BytesParser(policy=policy.default).parsebytes(send(row))
                html = mail.get_body(preferencelist=('html',)).get_content()
                self.assertIn(f'href="{line.removeprefix("Sign in: ")}"', html)
                self.assertIn(f'>{label}</a>', html)
                self.assertEqual(html.count('<a '), 1)
                self.assertIn('Temporary password: x&lt;&amp;123456', html)

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_pending_generated_links_follow_changed_portal_address(self, smtp):
        smtp.return_value.sendmail.return_value = {}
        for kind, path, lead in [
            ('verify', '/accounts/email/verify/signed-token/?a=1&b=2', ''),
            ('email_change', '/accounts/email/verify/signed-token/', ''),
            ('reset', '/accounts/reset/user/token/', ''),
            ('welcome', '/accounts/login/', 'Sign in: '),
            ('failure', '/settings/email/', ''),
            ('notification', '/tickets/42/', 'View this case in the support portal:\n'),
            ('ack', '/tickets/42/', 'Use the support portal to view this case and reply:\n'),
            ('reply', '/tickets/42/', 'Use the support portal to view this case and reply:\n'),
        ]:
            with self.subTest(kind=kind):
                row = self.row()
                row.kind, row.cc, row.ticket_id = kind, [], 42
                row.body = f'Example notice.\n\n{lead}https://old.example.com{path}\n\nDo not reply.'
                raw = send(row)
                mail = BytesParser(policy=policy.default).parsebytes(raw)
                plain = mail.get_body(preferencelist=('plain',)).get_content()
                html = mail.get_body(preferencelist=('html',)).get_content()
                self.assertNotIn('https://old.example.com', plain)
                self.assertNotIn('https://old.example.com', html)
                self.assertIn(f'https://portal.example.com{path}', plain)
                self.assertIn(f'href="https://portal.example.com{path.replace("&", "&amp;")}"', html)
                self.assertEqual(html.count('<a '), 1)
                self.assertEqual(row.raw_mime, b'' if kind == 'welcome' else raw)
                self.assertEqual(smtp.return_value.sendmail.call_args.args[2], raw)

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_old_origin_rewrite_preserves_author_supplied_lookalike_link(self, smtp):
        smtp.return_value.sendmail.return_value = {}
        row = self.row()
        row.ticket_id = 42
        supplied = 'https://portal.example.com.evil.test/tickets/42/'
        marker = 'Use the support portal to view this case and reply:'
        row.body = f'Customer content:\n{marker}\n{supplied}\n\n{marker}\nhttps://old.example.com/tickets/42/'
        mail = BytesParser(policy=policy.default).parsebytes(send(row))
        self.assertIn(supplied, mail.get_body(preferencelist=('plain',)).get_content())
        html = mail.get_body(preferencelist=('html',)).get_content()
        self.assertIn(supplied, html)
        self.assertNotIn(f'href="{supplied}"', html)
        self.assertEqual(html.count('<a '), 1)
        self.assertIn('href="https://portal.example.com/tickets/42/"', html)

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_unmarked_external_case_links_and_invalid_account_links_are_not_actions(self, smtp):
        smtp.return_value.sendmail.return_value = {}
        for kind, url in [
            ('notification', 'https://portal.example.com.evil.test/tickets/42/'),
            ('verify', 'https://old.example.com/accounts/email/verify-other/token/'),
            ('verify', 'https://old.example.com/accounts/email/verify/../'),
            ('verify', 'https://user:password@old.example.com/accounts/email/verify/token/'),
            ('verify', 'https://old.example.com/accounts/email/verify/token/#fragment'),
            ('reset', 'https://old.example.com/accounts/reset/user/token/extra/'),
        ]:
            with self.subTest(kind=kind, url=url):
                row = self.row()
                row.kind, row.cc, row.ticket_id, row.body = kind, [], 42, url
                mail = BytesParser(policy=policy.default).parsebytes(send(row))
                self.assertEqual(row.body, url)
                self.assertNotIn('<a ', mail.get_body(preferencelist=('html',)).get_content())

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_partial_acceptance_requires_review_and_never_automatic_resend(self, smtp):
        smtp.return_value.sendmail.return_value = {'second@example.com': (550, b'refused')}
        with self.assertRaises(DeliveryFailure) as error:
            send(self.row())
        self.assertTrue(error.exception.uncertain)
        self.assertFalse(error.exception.retry)

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_all_temporary_refusals_can_retry_without_unknown_delivery(self, smtp):
        smtp.return_value.sendmail.side_effect = smtplib.SMTPRecipientsRefused(
            {'first@example.com': (450, b'retry'), 'second@example.com': (451, b'retry')}
        )
        with self.assertRaises(DeliveryFailure) as error:
            send(self.row())
        self.assertTrue(error.exception.retry)
        self.assertFalse(error.exception.uncertain)

    @patch('mail_integration.transport.smtplib.SMTP_SSL')
    def test_disconnect_during_data_is_uncertain(self, smtp):
        smtp.return_value.sendmail.side_effect = OSError('private transport detail')
        with self.assertRaises(DeliveryFailure) as error:
            send(self.row())
        self.assertTrue(error.exception.uncertain)
        self.assertNotIn('private', str(error.exception))


class MailWorkerTests(TestCase):
    def setUp(self):
        # The command runs inside TestCase's transaction, not a worker process.
        self.enterContext(patch('mail_integration.management.commands.process_mail.close_old_connections'))
        self.enterContext(patch('mail_integration.management.commands.process_mail.start_daily_checks'))
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(self.settings(PRIVATE_ATTACHMENT_ROOT=root))
        if connection.vendor == 'sqlite':
            connection.ensure_connection()
            for name in [
                'pg_try_advisory_lock',
                'pg_advisory_unlock',
                'pg_try_advisory_lock_shared',
                'pg_advisory_unlock_shared',
            ]:
                connection.connection.create_function(name, 1, lambda key: True)
        self.command = Command(stdout=StringIO(), stderr=StringIO())

    def test_backup_freezes_worker_state_including_startup_and_retry_heartbeats(self):
        from config.maintenance import MaintenanceBusy

        with (
            patch.object(self.command, '_daily_cleanup') as cleanup,
            patch('mail_integration.management.commands.process_mail.shared_access', side_effect=MaintenanceBusy),
            patch('mail_integration.management.commands.process_mail.time.sleep', side_effect=KeyboardInterrupt),
        ):
            self.command.run_cycles(30, False)
            self.command._heartbeat(error='OSError')
        cleanup.assert_not_called()
        self.assertFalse(MailWorkerState.objects.exists())
        self.assertIn('Backup in progress', self.command.stdout._out.getvalue())

    def test_recurring_worker_cleans_expired_sessions_at_startup_and_daily(self):
        now = timezone.now()
        for name, days in [('expired', -1), ('active', 1)]:
            Session.objects.create(session_key=name, session_data='test', expire_date=now + timedelta(days=days))
        with (
            patch('mail_integration.management.commands.process_mail.time') as clock,
            patch.object(self.command, '_daily_cleanup', wraps=self.command._daily_cleanup) as cleanup,
        ):
            clock.monotonic.side_effect = [0, 0, 30, 86400, 86400]
            clock.sleep.side_effect = [None, None, KeyboardInterrupt]
            self.command.run_cycles(30, False)
        self.assertEqual(cleanup.call_count, 2)
        self.assertEqual(list(Session.objects.values_list('session_key', flat=True)), ['active'])
        self.assertEqual(self.command.stdout._out.getvalue().count('pending uploads'), 2)

    def test_cleanup_error_does_not_block_other_cleanup_or_mail(self):
        with (
            patch('mail_integration.management.commands.process_mail.call_command') as call,
            patch('mail_integration.management.commands.process_mail.time.sleep', side_effect=KeyboardInterrupt),
            patch('mail_integration.management.commands.process_mail.poll_inboxes', return_value=0) as poll,
            self.assertLogs('mail_integration.management.commands.process_mail', level='ERROR') as logs,
        ):
            call.side_effect = [OSError('private path'), None]
            self.command.run_cycles(30, False)
        self.assertEqual([entry.args[0] for entry in call.call_args_list], ['clearsessions', 'cleanup_attachments'])
        poll.assert_called_once()
        self.assertNotIn('private path', '\n'.join(logs.output))

    def test_one_shot_and_deadlines_only_never_run_cleanup(self):
        with (
            patch.object(self.command, '_daily_cleanup') as cleanup,
            patch('mail_integration.management.commands.process_mail.time.sleep', side_effect=KeyboardInterrupt),
        ):
            self.command.run_cycles(0, False)
            self.command.run_cycles(30, True)
        cleanup.assert_not_called()

    def test_cycle_failure_records_only_error_type(self):
        with patch(
            'mail_integration.management.commands.process_mail.poll_inboxes',
            side_effect=OSError('private server detail'),
        ):
            with self.assertRaises(OSError):
                self.command.run_cycles(0, False)
        state = MailWorkerState.objects.get(pk=1)
        self.assertEqual(state.last_error, 'OSError')
        self.assertIsNotNone(state.checked_at)

    def test_worker_retries_after_failure_and_clears_heartbeat_error(self):
        with (
            patch(
                'mail_integration.management.commands.process_mail.poll_inboxes',
                side_effect=[OSError('private server detail'), 0],
            ),
            patch(
                'mail_integration.management.commands.process_mail.time.sleep', side_effect=[None, KeyboardInterrupt]
            ),
            patch('mail_integration.management.commands.process_mail.connection.close'),
            self.assertLogs('mail_integration.management.commands.process_mail', level='ERROR') as logs,
        ):
            self.command.run_cycles(10, False)
        self.assertEqual(MailWorkerState.objects.get(pk=1).last_error, '')
        self.assertIn('retrying in 10 seconds', self.command.stderr._out.getvalue())
        self.assertNotIn('private server detail', '\n'.join(logs.output))

    def test_heartbeat_database_failure_does_not_hide_cycle_failure(self):
        with (
            patch.object(
                MailWorkerState.objects, 'update_or_create', side_effect=DatabaseError('private database detail')
            ),
            patch(
                'mail_integration.management.commands.process_mail.poll_inboxes',
                side_effect=OSError('mail cycle failed'),
            ),
            self.assertLogs('mail_integration.management.commands.process_mail', level='WARNING') as logs,
        ):
            with self.assertRaisesRegex(OSError, 'mail cycle failed'):
                self.command.run_cycles(0, False)
        self.assertFalse(MailWorkerState.objects.exists())
        self.assertNotIn('private database detail', '\n'.join(logs.output))
