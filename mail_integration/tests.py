import re
import ssl
import smtplib
import tempfile
from datetime import timedelta
from email.message import EmailMessage
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.db import transaction
from django.utils import timezone
from accounts.models import User
from tickets.test_workflow import WorkflowFixture
from tickets import workflow
from tickets.models import Ticket, Attachment
from .models import EmailProof, OutboundMail, InboundMail, MailboxCursor
from .services import queue_case, process_outbox
from .inbound import ingest, poll_inbox, identifiers, authenticated, parse
from .transport import send, DeliveryFailure, open_inbox


@override_settings(DEBUG=True, PORTAL_MAIL_ENABLED=True, PORTAL_BASE_URL='http://localhost:8000', MAIL_FROM='support@example.com',
                   MAIL_SMTP_HOST='smtp.example.com', MAIL_TRUSTED_AUTHSERV='mx.example.com')
class MailTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()
        self.customer.email = 'customer@example.com'
        self.customer.set_password('Original-safe-password-925!')
        self.customer.save()
        EmailProof.objects.create(user=self.customer, address=self.customer.email)

    def test_public_reply_queues_once_internal_note_never_queues(self):
        public = workflow.add_message(self.staff_a, self.ticket.pk, 'Public answer', 'public')
        workflow.add_message(self.staff_a, self.ticket.pk, 'Private secret', 'internal')
        self.assertEqual(OutboundMail.objects.count(), 1)
        item = OutboundMail.objects.get()
        self.assertEqual(item.message, public)
        self.assertIn('Public answer', item.body)
        self.assertNotIn('Private secret', item.body)

    def test_email_reply_rejects_solution_but_cannot_reopen_finished_case(self):
        workflow.claim_ticket(self.staff_a,self.ticket.pk)
        message = workflow.add_message(self.staff_a,self.ticket.pk,'Proposed fix','public',next_status='solution_given')
        outgoing = OutboundMail.objects.get(message=message)
        outgoing.status='sent'; outgoing.save()
        row = ingest(self.raw(ref=outgoing.rfc_message_id),'lifecycle:1')
        self.assertEqual(row.status,'accepted')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status,'pending_support')
        workflow.add_message(self.staff_a,self.ticket.pk,'Final fix','public',next_status='solution_given')
        self.ticket.refresh_from_db()
        workflow.transition_ticket(self.customer,self.ticket.pk,self.ticket.version,'closed','')
        late = ingest(self.raw(ref=outgoing.rfc_message_id,mid='<late@example.com>'),'lifecycle:2')
        self.assertEqual(late.status,'review')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status,'closed')

    def test_rollback_and_unverified_address_do_not_send(self):
        with transaction.atomic():
            workflow.add_message(self.staff_a, self.ticket.pk, 'Will roll back', 'public')
            transaction.set_rollback(True)
        self.assertFalse(OutboundMail.objects.exists())
        self.customer.email = 'changed@example.com'
        self.customer.save()
        workflow.add_message(self.staff_a, self.ticket.pk, 'Do not disclose', 'public')
        self.assertFalse(OutboundMail.objects.exists())

    def raw(self, *, sender='customer@example.com', subject='Purchase order fails', body='Cannot add order 10031.', mid='<incoming@example.com>', ref=None, trusted=True, auto=False, attachment=None):
        mail = EmailMessage()
        mail['From'], mail['To'], mail['Subject'], mail['Message-ID'] = sender, 'support@example.com', subject, mid
        if trusted: mail['Authentication-Results'] = 'mx.example.com; dmarc=pass header.from='+sender.rsplit('@',1)[-1]
        if ref: mail['In-Reply-To'] = ref
        if auto: mail['Auto-Submitted'] = 'auto-replied'
        mail.set_content(body)
        if attachment: mail.add_attachment(attachment[1], maintype='application', subtype='octet-stream', filename=attachment[0])
        return mail.as_bytes()

    def test_case_ack_dedup_and_contact_override_never_selects_recipient(self):
        self.ticket.contact_details = {'email':'someone-else@example.com'}
        self.ticket.save()
        queue_case(self.ticket)
        queue_case(self.ticket)
        row = OutboundMail.objects.get()
        self.assertEqual(row.recipient, self.customer.email)
        self.assertNotIn('someone-else', row.body)
        workflow.add_message(self.customer, self.ticket.pk, 'More details', 'public')
        self.assertEqual(OutboundMail.objects.count(),1)

    @patch('mail_integration.transport.send')
    def test_delivery_retry_ambiguity_and_stale_sending_are_not_blindly_resent(self, deliver):
        queue_case(self.ticket)
        row = OutboundMail.objects.get()
        deliver.side_effect = DeliveryFailure('Unavailable', retry=True)
        process_outbox()
        row.refresh_from_db()
        self.assertEqual((row.status,row.attempts), ('pending',1))
        self.assertGreater(row.next_attempt_at,timezone.now())
        OutboundMail.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now())
        deliver.side_effect = DeliveryFailure('Unknown',uncertain=True)
        process_outbox()
        row.refresh_from_db()
        self.assertEqual(row.status,'uncertain')
        deliver.reset_mock()
        process_outbox()
        deliver.assert_not_called()
        OutboundMail.objects.filter(pk=row.pk).update(status='sending',next_attempt_at=timezone.now()-timedelta(minutes=6))
        process_outbox()
        row.refresh_from_db()
        self.assertEqual(row.status,'uncertain')
        deliver.assert_not_called()

    @patch('mail_integration.transport.send')
    def test_delivery_rechecks_recipient_and_clears_reset_secret(self, deliver):
        queue_case(self.ticket)
        User.objects.filter(pk=self.customer.pk).update(email='changed@example.com')
        process_outbox()
        self.assertEqual(OutboundMail.objects.get().status,'cancelled')
        deliver.assert_not_called()
        self.client.post('/accounts/password-reset/',{'email':'changed@example.com'})
        process_outbox()
        self.assertEqual(OutboundMail.objects.get(kind='reset').body,'')

    @override_settings(PORTAL_MAIL_ENABLED=False)
    def test_disabled_mail_still_scrubs_expired_sensitive_bodies(self):
        expired = timezone.now() - timedelta(minutes=1)
        live = timezone.now() + timedelta(minutes=1)
        for kind, status in [('welcome', 'pending'), ('reset', 'failed'), ('verify', 'uncertain')]:
            OutboundMail.objects.create(
                dedup_key=f'expired:{kind}', kind=kind, user=self.customer,
                recipient=self.customer.email, subject='Secret', body='Sensitive value',
                rfc_message_id=f'<expired-{kind}@example.com>', status=status,
                expires_at=expired,
            )
        live_row = OutboundMail.objects.create(
            dedup_key='live:welcome', kind='welcome', user=self.customer,
            recipient=self.customer.email, subject='Secret', body='Still valid',
            rfc_message_id='<live-welcome@example.com>', expires_at=live,
        )

        self.assertEqual(process_outbox(), 0)
        self.assertEqual(list(OutboundMail.objects.filter(dedup_key__startswith='expired:').values_list('body', flat=True)), ['', '', ''])
        live_row.refresh_from_db()
        self.assertEqual((live_row.body, live_row.status), ('Still valid', 'pending'))

    def test_smtp_tls_headers_and_quit_failure_after_acceptance(self):
        queue_case(self.ticket)
        row = OutboundMail.objects.get()
        with patch('mail_integration.transport.smtplib.SMTP') as smtp:
            smtp.return_value.quit.side_effect = smtplib.SMTPServerDisconnected()
            send(row)
            connection = smtp.return_value
            context = connection.starttls.call_args.kwargs['context']
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            mail = connection.send_message.call_args.args[0]
            self.assertEqual(mail['Message-ID'], row.rfc_message_id)
            self.assertEqual(mail['Auto-Submitted'],'auto-generated')
            self.assertEqual(mail['To'],self.customer.email)
            connection.send_message.side_effect = TimeoutError()
            with self.assertRaises(DeliveryFailure) as failure: send(row)
            self.assertTrue(failure.exception.uncertain)

    @override_settings(MAIL_SMTP_USER='mail-user', MAIL_SMTP_PASSWORD='test-secret')
    def test_tls_failure_never_sends_credentials(self):
        queue_case(self.ticket)
        with patch('mail_integration.transport.smtplib.SMTP') as smtp:
            smtp.return_value.starttls.side_effect = ssl.SSLError('TLS failed')
            with self.assertRaises(DeliveryFailure): send(OutboundMail.objects.get())
            smtp.return_value.login.assert_not_called()
            smtp.return_value.send_message.assert_not_called()

    def test_verified_new_mail_creates_once_and_reply_matches_references(self):
        row = ingest(self.raw(),'inbox:1')
        self.assertEqual(row.status,'accepted')
        self.assertEqual(row.ticket.requester,self.customer)
        self.assertEqual(ingest(self.raw(),'inbox:99').pk,row.pk)
        ack = OutboundMail.objects.get(ticket=row.ticket)
        reply = ingest(self.raw(mid='<reply@example.com>',ref=ack.rfc_message_id,body='An additional detail'), 'inbox:2')
        self.assertEqual(reply.ticket_id,row.ticket_id)
        self.assertEqual(reply.message.body.strip(),'An additional detail')
        self.assertEqual(OutboundMail.objects.filter(ticket=row.ticket).count(),1)

    def test_forged_subject_untrusted_duplicate_addresses_and_wrong_requester_need_review(self):
        row = ingest(self.raw(subject=f'Re: [{self.ticket.reference}] Update'),'1')
        self.assertEqual(row.status,'review')
        row = ingest(self.raw(mid='<untrusted@example.com>',trusted=False),'2')
        self.assertEqual(row.status,'review')
        User.objects.create_user('duplicate',email=self.customer.email)
        row = ingest(self.raw(mid='<duplicate@example.com>'),'3')
        self.assertEqual(row.status,'review')
        User.objects.get(username='duplicate').delete()
        queue_case(self.ticket)
        other = User.objects.create_user('other',email='other@example.com',first_name='Other',company=self.company)
        EmailProof.objects.create(user=other,address=other.email)
        row = ingest(self.raw(sender=other.email,mid='<cross@example.com>',ref=OutboundMail.objects.get().rfc_message_id),'4')
        self.assertEqual(row.status,'review')
        self.assertFalse(self.ticket.messages.exists())

    def test_automatic_and_own_mail_do_not_loop(self):
        for index, raw in enumerate([self.raw(auto=True), self.raw(sender='support@example.com',mid='<self@example.com>')]):
            self.assertEqual(ingest(raw,str(index)).status,'ignored')
        self.assertEqual(Ticket.objects.count(),1)
        self.assertFalse(OutboundMail.objects.exists())

    def test_authentication_comments_duplicate_headers_and_control_character_ids(self):
        mail = parse(self.raw())
        mail.replace_header('Authentication-Results','mx.example.com; dmarc=pass (p=none dis=none) header.from=example.com')
        self.assertTrue(authenticated(mail,self.customer.email))
        mail['Authentication-Results'] = 'mx.example.com; dmarc=pass header.from=example.com'
        self.assertFalse(authenticated(mail,self.customer.email))
        self.assertEqual(identifiers('<bad\x00@example.com>'),[])

    def test_delivery_retry_is_admin_only_and_requires_confirmation(self):
        queue_case(self.ticket)
        row = OutboundMail.objects.get()
        row.status = 'uncertain'
        row.save()
        path = f'/settings/email/delivery/{row.pk}/retry/'
        self.client.force_login(self.staff_a)
        self.assertEqual(self.client.post(path,{'confirm':'yes'}).status_code,403)
        User.objects.filter(pk=self.staff_a.pk).update(is_superuser=True)
        self.assertEqual(self.client.post(path).status_code,302)
        row.refresh_from_db()
        self.assertEqual(row.status,'uncertain')
        self.assertEqual(self.client.post(path,{'confirm':'yes'}).status_code,302)
        row.refresh_from_db()
        self.assertEqual(row.status,'pending')

    def test_completed_or_archived_reply_requires_review(self):
        queue_case(self.ticket)
        Ticket.objects.filter(pk=self.ticket.pk).update(archived_at=timezone.now())
        row = ingest(self.raw(ref=OutboundMail.objects.get().rfc_message_id),'1')
        self.assertEqual(row.status,'review')

    @patch('tickets.attachments.scan_file', return_value='approved')
    def test_inbound_files_reuse_private_upload_checks_and_scanner(self, scan):
        with tempfile.TemporaryDirectory() as folder, override_settings(PRIVATE_ATTACHMENT_ROOT=folder):
            row = ingest(self.raw(attachment=('trace.txt',b'Order error 305')),'1')
            self.assertEqual(row.status,'accepted')
            item = Attachment.objects.get(ticket=row.ticket)
            self.assertEqual(item.scan_status,'approved')
            scan.assert_called_once()
            self.client.force_login(self.staff_a)
            response = self.client.get(f'/settings/email/{row.pk}/')
            self.assertContains(response,'trace.txt')
            rejected = ingest(self.raw(mid='<exe@example.com>',attachment=('unsafe.exe',b'MZ executable')),'2')
            self.assertEqual(rejected.status,'review')
            self.assertEqual(Attachment.objects.count(),1)

    def test_inbound_dedup_survives_case_removal(self):
        row = ingest(self.raw(),'1')
        row.ticket.events.all().delete()
        row.ticket.delete()
        row.refresh_from_db()
        self.assertIsNone(row.ticket)
        self.assertEqual(bytes(row.raw), b'')
        self.assertEqual(row.body,'')
        self.assertEqual(ingest(self.raw(),'2').pk,row.pk)
        self.assertEqual(Ticket.objects.count(),1)

    def test_reset_generic_response_unique_address_fixed_origin_and_single_use(self):
        response = self.client.post('/accounts/password-reset/',{'email':self.customer.email},HTTP_HOST='127.0.0.1')
        absent = self.client.post('/accounts/password-reset/',{'email':'absent@example.com'})
        self.assertEqual(response.url,absent.url)
        row = OutboundMail.objects.get(kind='reset')
        self.assertIn('http://localhost:8000/accounts/reset/',row.body)
        self.assertNotIn('127.0.0.1',row.body)
        path = re.search(r'http://localhost:8000([^\s]+)',row.body)[1]
        confirm = self.client.get(path)
        self.assertEqual(confirm.status_code,302)
        result = self.client.post(confirm.url,{'new_password1':'New-safe-password-1295!', 'new_password2':'New-safe-password-1295!'})
        self.assertEqual(result.url,'/accounts/reset-complete/')
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.check_password('New-safe-password-1295!'))
        self.assertContains(self.client.get(path),'invalid or expired')
        User.objects.create_user('duplicate',email=self.customer.email)
        self.client.post('/accounts/password-reset/',{'email':self.customer.email})
        self.assertEqual(OutboundMail.objects.filter(kind='reset').count(),1)

    def test_reset_rate_limit_and_expiration(self):
        for _ in range(7): self.client.post('/accounts/password-reset/',{'email':self.customer.email})
        self.assertEqual(OutboundMail.objects.filter(kind='reset').count(),5)
        row = OutboundMail.objects.filter(kind='reset').first()
        path = re.search(r'http://localhost:8000([^\s]+)',row.body)[1]
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            self.assertContains(self.client.get(path),'invalid or expired')

    def test_verification_requires_signed_in_owner_and_post(self):
        EmailProof.objects.all().delete()
        self.client.force_login(self.customer)
        self.client.post('/accounts/email/verify/')
        row = OutboundMail.objects.get(kind='verify')
        path = re.search(r'http://localhost:8000([^\s]+)',row.body)[1]
        self.assertEqual(self.client.get(path).status_code,200)
        self.assertFalse(EmailProof.objects.exists())
        self.client.force_login(self.staff_a)
        self.assertEqual(self.client.post(path).status_code,400)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.post(path).status_code,302)
        self.assertTrue(EmailProof.objects.filter(user=self.customer).exists())
        self.assertEqual(OutboundMail.objects.filter(kind='ack').count(),1)

    def test_review_roles_and_identity_confirmation(self):
        row = ingest(self.raw(trusted=False,body='<script>alert(1)</script>'),'1')
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get('/settings/email/').status_code,403)
        self.assertEqual(self.client.post(f'/settings/email/{row.pk}/',{'action':'reject'}).status_code,403)
        self.client.force_login(self.staff_a)
        response = self.client.get(f'/settings/email/{row.pk}/')
        self.assertContains(response,'&lt;script&gt;')
        self.assertNotContains(response,'<script>alert')
        response = self.client.post(f'/settings/email/{row.pk}/',{'action':'accept','requester':self.customer.pk,'body':'Reviewed message'})
        self.assertEqual(response.status_code,200)
        row.refresh_from_db()
        self.assertEqual(row.status,'review')
        response = self.client.post(f'/settings/email/{row.pk}/',{'action':'accept','requester':self.customer.pk,'body':'Reviewed message','confirmed':'on'})
        self.assertEqual(response.status_code,302)
        row.refresh_from_db()
        self.assertEqual(row.reviewed_by,self.staff_a)
        self.assertEqual(row.status,'accepted')

    @override_settings(MAIL_IMAP_HOST='imap.example.com', MAIL_IMAP_USER='inbox')
    @patch('mail_integration.transport.open_inbox')
    def test_imap_starts_after_existing_mail_then_uses_peek_and_uid_dedup(self, connect):
        inbox = connect.return_value
        inbox.select.return_value = ('OK',[b'1'])
        inbox.response.return_value = ('UIDVALIDITY',[b'10'])
        raw = self.raw()
        inbox.uid.return_value = ('OK',[b'5'])
        self.assertEqual(poll_inbox(),0)
        self.assertEqual(MailboxCursor.objects.get().uid,5)
        inbox.uid.side_effect = [('OK',[b'5 6']),('OK',[b'6 (RFC822.SIZE '+str(len(raw)).encode()+b')']),('OK',[(b'6 (BODY[]',raw),b')'])]
        self.assertEqual(poll_inbox(),1)
        self.assertTrue(inbox.select.call_args.kwargs['readonly'])
        self.assertIn('BODY.PEEK[]',inbox.uid.call_args.args[2])
        self.assertEqual(InboundMail.objects.count(),1)
        inbox.uid.side_effect = [('OK',[b'6'])]
        self.assertEqual(poll_inbox(),0)
        self.assertEqual(MailboxCursor.objects.get().uid,6)

    @override_settings(MAIL_IMAP_HOST='imap.example.com', MAIL_IMAP_USER='inbox', MAIL_IMAP_SECURITY='ssl')
    def test_imap_uses_verified_ssl(self):
        with patch('mail_integration.transport.imaplib.IMAP4_SSL') as imap:
            open_inbox()
            self.assertTrue(imap.call_args.kwargs['ssl_context'].check_hostname)
            imap.return_value.login.assert_called_once()
