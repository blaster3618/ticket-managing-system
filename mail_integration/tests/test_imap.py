"""Regression tests for IMAP UID polling without changing mailbox read state."""

from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.core.exceptions import PermissionDenied

from ..inbound import accept, ingest, poll_inbox
from ..models import EmailProof, InboundMail, MailboxCursor
from accounts.models import Company, User
from tickets.models import Ticket


class FakeIMAP:
    def __init__(self):
        self.messages = {1: b'From: old@example.com\r\n\r\nOld mail'}
        self.downloads = []
        self.readonly = None
        self.closed = False
        self.validity = b'1234'
        self.fail_body = False

    def select(self, folder, readonly=False):
        self.readonly = readonly
        return 'OK', [b'1']

    def response(self, label):
        assert label == 'UIDVALIDITY'
        return label, [self.validity]

    def uid(self, command, *args):
        if command == 'search':
            start = int(args[-1].split(':')[0])
            matching = [uid for uid in self.messages if uid >= start]
            return 'OK', [b' '.join(str(uid).encode() for uid in sorted(matching))]
        assert command == 'fetch'
        uid = int(args[0])
        query = args[1]
        data = self.messages[uid]
        if query == '(RFC822.SIZE)':
            return 'OK', [f'1 (UID {uid} RFC822.SIZE {len(data)})'.encode()]
        if self.fail_body:
            raise OSError('Temporary failure')
        assert query.startswith('(BODY.PEEK[]<0.')
        self.downloads.append(uid)
        return 'OK', [(b'1 (BODY[]', data), b')']

    def logout(self):
        self.closed = True

    def shutdown(self):
        self.closed = True


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM='support@example.com',
    MAIL_IMAP_HOST='imap.example.com',
    MAIL_IMAP_PORT=993,
    MAIL_IMAP_USER='support@example.com',
    MAIL_IMAP_PASSWORD='test',
    MAIL_IMAP_FOLDER='INBOX',
    MAIL_TRUSTED_AUTHSERV='',
)
class IMAPPollTests(TestCase):
    @override_settings(
        MAIL_SUPPORT_IMAP_HOST='imap.example.com',
        MAIL_SUPPORT_IMAP_PORT=993,
        MAIL_SUPPORT_IMAP_SECURITY='ssl',
        MAIL_SUPPORT_IMAP_USER='help@example.com',
        MAIL_SUPPORT_IMAP_PASSWORD='test',
        MAIL_SUPPORT_IMAP_OAUTH2_TOKEN='',
        MAIL_SUPPORT_IMAP_FOLDER='INBOX',
    )
    def test_primary_and_support_inboxes_have_independent_cursors(self):
        from ..inbound import poll_inboxes

        primary, support = FakeIMAP(), FakeIMAP()

        def connect(mailbox=None):
            return support if mailbox and mailbox['user'] == 'help@example.com' else primary

        with patch('mail_integration.transport.open_inbox', side_effect=connect):
            self.assertEqual(poll_inboxes(), 0)
            primary.messages[2] = b'From: one@example.com\r\nMessage-ID: <one@example.com>\r\n\r\nOne'
            support.messages[2] = b'From: two@example.com\r\nMessage-ID: <two@example.com>\r\n\r\nTwo'
            self.assertEqual(poll_inboxes(), 2)
        self.assertEqual(MailboxCursor.objects.count(), 2)
        self.assertEqual(InboundMail.objects.filter(status='review').count(), 2)

    def test_baseline_and_incremental_uid_processing(self):
        inbox = FakeIMAP()
        with patch('mail_integration.transport.open_inbox', return_value=inbox):
            self.assertEqual(poll_inbox(), 0)
            self.assertTrue(inbox.readonly)
            inbox.messages[2] = (
                b'From: customer@example.com\r\nMessage-ID: <second@example.com>\r\nSubject: New request\r\n\r\nHello'
            )
            self.assertEqual(poll_inbox(), 1)
            self.assertEqual(InboundMail.objects.get().subject, 'New request')
            self.assertEqual(poll_inbox(), 0)
            self.assertEqual(inbox.downloads, [2])
            self.assertIn(2, inbox.messages)

    @override_settings(MAIL_MAX_BYTES=60)
    def test_oversized_email_not_downloaded(self):
        inbox = FakeIMAP()
        with patch('mail_integration.transport.open_inbox', return_value=inbox):
            poll_inbox()
            inbox.messages[2] = b'x' * 100
            self.assertEqual(poll_inbox(), 1)
            self.assertEqual(InboundMail.objects.get().status, 'review')
            self.assertEqual(inbox.downloads, [])

    def test_failure_does_not_skip_unprocessed_uid(self):
        inbox = FakeIMAP()
        with patch('mail_integration.transport.open_inbox', return_value=inbox):
            poll_inbox()
            inbox.messages[2] = b'From: a@example.com\r\nMessage-ID: <a@example.com>\r\n\r\nA'
            inbox.messages[3] = b'From: b@example.com\r\nMessage-ID: <b@example.com>\r\n\r\nB'
            inbox.fail_body = True
            self.assertEqual(poll_inbox(), 0)
            self.assertIn('OSError', MailboxCursor.objects.get().error)
            inbox.fail_body = False
            self.assertEqual(poll_inbox(limit=1), 1)
            self.assertEqual(poll_inbox(), 1)
            self.assertEqual(InboundMail.objects.count(), 2)

    def test_connection_error_does_not_leak_password(self):
        with patch('mail_integration.transport.open_inbox', side_effect=OSError('private password')):
            self.assertEqual(poll_inbox(), 0)
        cursor = MailboxCursor.objects.get()
        self.assertNotIn('private', cursor.error)

    def test_failed_logout_still_closes_the_connection(self):
        inbox = FakeIMAP()
        with (
            patch('mail_integration.transport.open_inbox', return_value=inbox),
            patch.object(inbox, 'logout', side_effect=OSError('Logout failed')),
        ):
            self.assertEqual(poll_inbox(), 0)
        self.assertTrue(inbox.closed)

    def test_uidvalidity_reset(self):
        inbox = FakeIMAP()
        with patch('mail_integration.transport.open_inbox', return_value=inbox):
            poll_inbox()
            inbox.validity = b'1235'
            inbox.messages = {1: b'From: new@example.com\r\nMessage-ID: <new@example.com>\r\n\r\nNew'}
            self.assertEqual(poll_inbox(), 1)


@override_settings(
    MAIL_IMAP_HOST='imap.example.com',
    MAIL_IMAP_PORT=993,
    MAIL_IMAP_SECURITY='ssl',
    MAIL_IMAP_USER='support@example.com',
    MAIL_IMAP_PASSWORD='password',
)
class IMAPTransportTests(SimpleTestCase):
    @patch('mail_integration.transport.imaplib.IMAP4_SSL')
    def test_993_uses_verified_tls_and_login(self, cls):
        from ..transport import open_inbox

        connection = open_inbox()
        self.assertIs(connection, cls.return_value)
        self.assertEqual(cls.call_args.args[:2], ('imap.example.com', 993))
        self.assertIsNotNone(cls.call_args.kwargs['ssl_context'])
        cls.return_value.login.assert_called_once_with('support@example.com', 'password')


@override_settings(MAIL_TRUSTED_AUTHSERV='mx.example.com')
class ReviewOnlyIntakeTests(TestCase):
    def setUp(self):
        company = Company.objects.create(name='Inbound customer')
        self.customer = User.objects.create_user(
            'inbound', email='customer@example.com', first_name='Customer', company=company, must_change_password=False
        )
        EmailProof.objects.create(user=self.customer, address=self.customer.email)
        self.raw = (
            b'From: customer@example.com\r\nMessage-ID: <review@example.com>\r\n'
            b'Authentication-Results: mx.example.com; dmarc=pass header.from=example.com\r\n'
            b'Subject: New request\r\n\r\nPlease investigate.'
        )

    def test_even_verified_authenticated_mail_stays_in_review(self):
        row = ingest(self.raw, 'review-source')
        self.assertEqual(row.status, 'review')
        self.assertFalse(Ticket.objects.exists())

    def test_conversion_requires_active_staff_reviewer(self):
        row = InboundMail.objects.create(
            dedup_key='manual',
            raw=self.raw,
            sender=self.customer.email,
            subject='Manual request',
            body='Please investigate.',
        )
        inactive = User.objects.create_user('inactive', is_superuser=True, is_active=False)
        for reviewer in [None, self.customer, inactive]:
            with self.subTest(reviewer=reviewer), self.assertRaises(PermissionDenied):
                accept(row.pk, self.customer, reviewer=reviewer)
        staff = User.objects.create_user('reviewer', is_superuser=True)
        accepted = accept(row.pk, self.customer, reviewer=staff)
        self.assertEqual(accepted.status, 'accepted')
        self.assertEqual(accepted.ticket.requester, self.customer)
        self.assertEqual(accepted.reviewed_by, staff)
