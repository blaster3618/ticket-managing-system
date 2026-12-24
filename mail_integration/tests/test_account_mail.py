import uuid
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from ..models import OutboundMail
from .. import services
from ..transport import DeliveryFailure, send


@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM='no-reply@example.com',
    MAIL_SMTP_HOST='smtp.example.com',
    PORTAL_BASE_URL='https://portal.example.com',
)
class AccountChangeMailTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            'change-mail',
            email='original@example.com',
            password='current-password',
            pending_email='replacement@example.com',
            email_change_token=uuid.uuid4(),
        )

    def test_change_mail_is_private_deduplicated_and_sensitive(self):
        row = services.queue_email_change(self.user)
        self.assertEqual(row.pk, services.queue_email_change(self.user).pk)
        self.assertEqual(OutboundMail.objects.filter(kind='email_alert').count(), 1)
        self.assertEqual((row.recipient, row.cc, row.ticket_id), ('replacement@example.com', [], None))
        self.assertLessEqual(len(row.dedup_key), 120)
        self.assertIn('/verify/', row.body)
        with patch('mail_integration.transport.send', return_value=b'Private link MIME'):
            self.assertEqual(services.process_outbox(), 2)
        row.refresh_from_db()
        self.assertEqual((row.status, row.body, row.sent_sync_status), ('sent', '', 'pending'))
        OutboundMail.objects.filter(pk=row.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        with override_settings(PORTAL_MAIL_ENABLED=False):
            services.process_outbox()
        row.refresh_from_db()
        self.assertEqual(bytes(row.raw_mime), b'')
        self.assertEqual(row.sent_sync_status, 'expired')

    def test_superseded_intent_and_password_changes_cancel_before_delivery(self):
        for change in ['intent', 'password']:
            with self.subTest(change=change):
                row = services.queue_email_change(self.user)
                if change == 'intent':
                    self.user.email_change_token = uuid.uuid4()
                else:
                    self.user.set_password('replacement-password')
                self.user.save()
                with patch('mail_integration.transport.send', return_value=b'MIME') as send:
                    self.assertEqual(services.process_outbox(), 1)
                row.refresh_from_db()
                self.assertEqual((row.status, row.body), ('cancelled', ''))

    def test_previous_address_alert_survives_identity_password_and_status_changes(self):
        services.queue_email_change(self.user)
        self.assertEqual(OutboundMail.objects.filter(kind='email_alert').count(), 1)
        alert = OutboundMail.objects.get(kind='email_alert')
        self.assertEqual((alert.recipient, alert.cc, alert.ticket_id), ('original@example.com', [], None))
        for secret in (
            'replacement@example.com',
            str(self.user.email_change_token),
            self.user.get_session_auth_hash(),
            '/verify/',
        ):
            self.assertNotIn(secret, alert.body)
        self.user.email = 'replacement@example.com'
        self.user.pending_email, self.user.email_change_token, self.user.is_active = '', None, False
        self.user.set_password('changed-password')
        self.user.save()
        from accounts.account_identity import cancel_identity_mail

        cancel_identity_mail(self.user)
        alert.cc = ['copy@example.com']
        alert.save()
        with patch('mail_integration.transport.send', return_value=b'Alert MIME'):
            self.assertEqual(services.process_outbox(), 1)
        alert.refresh_from_db()
        self.assertEqual(
            (alert.recipient, alert.cc, alert.status, alert.body), ('original@example.com', [], 'sent', '')
        )
        OutboundMail.objects.filter(pk=alert.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        with override_settings(PORTAL_MAIL_ENABLED=False):
            services.process_outbox()
        alert.refresh_from_db()
        self.assertEqual((bytes(alert.raw_mime), alert.sent_sync_status), (b'', 'expired'))

    def test_alert_queue_failure_rolls_back_new_address_verification(self):
        from django.core.exceptions import ValidationError

        enqueue = services.enqueue

        def fail_alert(*args, **kwargs):
            row = enqueue(*args, **kwargs)
            if args[1] == 'email_alert':
                raise ValidationError('Alert could not be queued.')
            return row

        with patch('mail_integration.services.enqueue', side_effect=fail_alert):
            with self.assertRaises(ValidationError):
                services.queue_email_change(self.user)
        self.assertFalse(OutboundMail.objects.exists())

    def test_current_primary_verification_discards_any_cc(self):
        row = services.queue_verification(self.user)
        row.cc = ['copy@example.com']
        row.save()
        with patch('mail_integration.transport.send', return_value=b'MIME') as send:
            services.process_outbox()
        self.assertEqual(send.call_args.args[0].cc, [])

    def test_verification_uses_requested_subject_and_welcome_copy(self):
        row = services.queue_verification(self.user)
        self.assertEqual(row.subject, 'Aureus - SAP B1 Support Portal - Email Verification')
        for text in (
            'Dear Valued User,',
            'Welcome to the Aureus Support Portal!',
            'To activate your account,',
            'Submit support requests and report system issues.',
            'Track the status of your support tickets.',
            'Communicate with our support team.',
            'View your support ticket history.',
            'contact our support team for assistance.',
            'one hour',
        ):
            self.assertIn(text, row.body)
        self.assertEqual(sum(line.startswith('https://') for line in row.body.splitlines()), 1)

    def test_transport_refuses_account_mail_with_cc(self):
        row = services.queue_email_change(self.user)
        row.cc = ['copy@example.com']
        for kind in ('email_change', 'email_alert'):
            with self.subTest(kind=kind):
                row.kind = kind
                with patch('mail_integration.transport.smtplib.SMTP_SSL') as smtp:
                    with self.assertRaises(DeliveryFailure):
                        send(row)
                smtp.assert_not_called()
