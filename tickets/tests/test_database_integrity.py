"""Real PostgreSQL writes verify F02/F03, not just model validation."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch
import uuid

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.http import Http404
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import Company, Entity, User
from mail_integration.models import InboundMail, OutboundMail
from tickets.attachments import download_attachment, private_path, upload_attachment
from tickets.models import Attachment, Component, Message, Ticket
from tickets.permissions import visible_messages, visible_tickets
from tickets.queries import filtered_tickets
from tickets.workflow import add_message, create_ticket, delete_ticket


@skipUnless(connection.vendor == 'postgresql', 'Requires real PostgreSQL constraints and concurrent transactions.')
@override_settings(PORTAL_MAIL_ENABLED=False, MAIL_CONFIGURATION_FILE=None)
class DatabaseIntegrityTests(TransactionTestCase):
    def setUp(self):
        self.files = TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        self.settings_override = override_settings(PRIVATE_ATTACHMENT_ROOT=self.files.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.group = Company.objects.create(name='North Group')
        self.other_group = Company.objects.create(name='South Group')
        self.company = Entity.objects.create(company=self.group, name='North Trading')
        self.other_company = Entity.objects.create(company=self.other_group, name='South Trading')
        self.customer = User.objects.create_user(
            'north',
            'north@example.test',
            'test-password',
            first_name='North',
            company=self.group,
            must_change_password=False,
        )
        self.peer = User.objects.create_user(
            'peer',
            'peer@example.test',
            'test-password',
            first_name='Peer',
            company=self.group,
            must_change_password=False,
        )
        self.outsider = User.objects.create_user(
            'south',
            'south@example.test',
            'test-password',
            first_name='South',
            company=self.other_group,
            must_change_password=False,
        )
        self.admin = User.objects.create_superuser(
            'operator', 'operator@example.test', 'test-password', must_change_password=False
        )
        self.component = Component.objects.create(name='Integration module')
        self.ticket = self.case(self.customer, self.company)
        self.other = self.case(self.outsider, self.other_company)
        self.message = add_message(self.admin, self.ticket.pk, 'Public investigation update', 'public')
        self.other_message = add_message(self.admin, self.other.pk, 'South update', 'public')

    def case(self, customer, company=None, actor=None, group=None):
        return create_ticket(
            actor or customer,
            customer,
            'Reconcile inventory transfer',
            self.component,
            'Transfer fails after selecting a warehouse.',
            'Transfer saves.',
            'Validation message.',
            None,
            'normal',
            entity=company,
            company=group,
        )

    def rejected(self, name, action):
        with self.assertRaises(IntegrityError) as caught:
            with transaction.atomic():
                action()
                with connection.cursor() as cursor:
                    cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        self.assertEqual(caught.exception.__cause__.diag.constraint_name, name)

    def outbound(self, **overrides):
        unique = uuid.uuid4().hex
        values = dict(
            dedup_key=unique,
            rfc_message_id=f'<{unique}@example.test>',
            kind='notification',
            recipient='north@example.test',
            subject='Case update',
            body='Public update',
            ticket=self.ticket,
            message=self.message,
            event=self.ticket.events.first(),
            audience='customer',
        )
        values.update(overrides)
        return OutboundMail.objects.create(**values)

    def test_database_rejects_case_insensitive_identity_bypassing_forms(self):
        self.rejected(
            'user_username_ci_uniq', lambda: User.objects.create(username='NORTH', email='other@example.test')
        )
        self.rejected(
            'user_email_ci_uniq', lambda: User.objects.filter(pk=self.peer.pk).update(email='NORTH@EXAMPLE.TEST')
        )
        User.objects.create(username='blank-one', email='')
        User.objects.create(username='blank-two', email='')

    def test_concurrent_identity_writes_have_one_winner(self):
        for field, variants in [
            ('username', ('Concurrent', 'CONCURRENT')),
            ('email', ('new@example.test', 'NEW@example.test')),
        ]:
            barrier = Barrier(2)

            def write(index):
                close_old_connections()
                try:
                    with connections['default'].cursor() as cursor:
                        cursor.execute("SET lock_timeout = '5s'")
                    barrier.wait(timeout=5)
                    try:
                        with transaction.atomic():
                            User.objects.filter(pk=(self.peer.pk, self.outsider.pk)[index]).update(
                                **{field: variants[index]}
                            )
                        return 'saved'
                    except IntegrityError as error:
                        return error.__cause__.diag.constraint_name
                finally:
                    connections['default'].close()

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(write, (0, 1)))
            self.assertCountEqual(results, ['saved', f'user_{field}_ci_uniq'])

    def test_parent_guard_allows_only_whole_group_deletion(self):
        group = Company.objects.create(name='Disposable')
        parent = group.entities.get(is_parent=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM accounts_entity WHERE id = %s', [parent.pk])
        for update in ({'is_parent': False}, {'company': self.other_group}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Entity.objects.filter(pk=parent.pk).update(**update)
        group.delete()
        self.assertFalse(Entity.objects.filter(pk=parent.pk).exists())

    def test_company_parent_and_missing_group_rejected(self):
        self.rejected(
            'ticket_entity_group_fk', lambda: Ticket.objects.filter(pk=self.ticket.pk).update(entity=self.other_company)
        )
        for field in ('company', 'entity'):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Ticket.objects.filter(pk=self.ticket.pk).update(**{field: None})
        self.rejected(
            'ticket_entity_group_fk', lambda: Entity.objects.filter(pk=self.company.pk).update(company=self.other_group)
        )

    def test_attachments_and_mail_cannot_reference_another_case(self):
        self.rejected(
            'attachment_message_ticket_fk',
            lambda: Attachment.objects.create(
                ticket=self.ticket,
                message=self.other_message,
                uploader=self.customer,
                storage_key=uuid.uuid4().hex,
                original_filename='example.txt',
                content_type='text/plain',
                size=4,
            ),
        )
        self.rejected('outbound_message_ticket_fk', lambda: self.outbound(message=self.other_message, event=None))
        self.rejected('outbound_event_ticket_fk', lambda: self.outbound(message=None, event=self.other.events.first()))
        self.rejected(
            'inbound_message_ticket_fk',
            lambda: InboundMail.objects.create(
                dedup_key=uuid.uuid4().hex, ticket=self.ticket, message=self.other_message
            ),
        )
        self.rejected('outbound_message_has_ticket', lambda: self.outbound(ticket=None, event=None))
        self.rejected('outbound_event_has_ticket', lambda: self.outbound(ticket=None, message=None))
        self.rejected(
            'inbound_message_has_ticket',
            lambda: InboundMail.objects.create(dedup_key=uuid.uuid4().hex, message=self.message),
        )

    def test_changing_message_parent_cannot_break_existing_attachment_or_mail(self):
        self.outbound()
        self.rejected(
            'outbound_message_ticket_fk', lambda: Message.objects.filter(pk=self.message.pk).update(ticket=self.other)
        )

    def test_optional_mail_and_historical_group_choices_remain_legal(self):
        self.outbound(kind='verify', ticket=None, message=None, event=None, audience='')
        self.outbound(message=None, event=None)
        group_self = self.case(self.customer)
        self.assertTrue(group_self.entity.is_parent)
        on_behalf = self.case(self.customer, self.other_company, actor=self.admin, group=self.other_group)
        self.assertEqual(on_behalf.company_id, self.other_group.pk)
        User.objects.filter(pk=self.customer.pk).update(company=self.other_group)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.company_id, self.group.pk)

    def test_cross_group_conversation_and_file_access_stays_private(self):
        note = add_message(self.admin, self.ticket.pk, 'Internal diagnostic findings', 'internal')
        attachment = upload_attachment(
            self.customer,
            self.ticket.pk,
            self.message.pk,
            SimpleUploadedFile('diagnostic.txt', b'Example upload for integrity testing.'),
        )
        self.assertEqual(attachment.scan_status, 'approved')
        self.assertTrue(private_path(attachment.storage_key).is_file())
        self.assertNotIn(note, visible_messages(self.customer, self.ticket))
        self.assertFalse(visible_tickets(self.peer).filter(pk=self.ticket.pk).exists())
        self.assertFalse(visible_tickets(self.outsider).filter(pk=self.ticket.pk).exists())
        self.assertTrue(filtered_tickets(self.peer, {}, organisation_table=True).filter(pk=self.ticket.pk).exists())
        self.assertFalse(
            filtered_tickets(self.outsider, {}, organisation_table=True).filter(pk=self.ticket.pk).exists()
        )
        for actor in (self.peer, self.outsider):
            with self.assertRaises(Http404):
                download_attachment(actor, attachment.pk)
        response = download_attachment(self.customer, attachment.pk)
        self.assertIn(b'Example upload', b''.join(response.streaming_content))
        response.close()
        with self.assertRaises(PermissionDenied):
            upload_attachment(
                self.customer,
                self.ticket.pk,
                self.other_message.pk,
                SimpleUploadedFile('wrong.txt', b'Wrong association'),
            )

    def test_case_deletion_preserves_inbound_tombstone_and_removes_owned_files(self):
        attachment = upload_attachment(
            self.customer,
            self.ticket.pk,
            self.message.pk,
            SimpleUploadedFile('delete-test.txt', b'Delete this test attachment only.'),
        )
        path = private_path(attachment.storage_key)
        incoming = InboundMail.objects.create(
            dedup_key=uuid.uuid4().hex,
            ticket=self.ticket,
            message=self.message,
            raw=b'private',
            body='private',
            sender='north@example.test',
        )
        self.outbound()
        self.ticket.refresh_from_db()
        delete_ticket(self.admin, self.ticket.pk, self.ticket.version, self.ticket.reference)
        incoming.refresh_from_db()
        self.assertIsNone(incoming.ticket_id)
        self.assertIsNone(incoming.message_id)
        self.assertEqual(incoming.body, '')
        self.assertFalse(path.exists())
        self.assertFalse(OutboundMail.objects.filter(ticket_id=self.ticket.pk).exists())
        self.assertTrue(Ticket.objects.filter(pk=self.other.pk).exists())

    def test_profile_constraint_race_returns_a_validation_error(self):
        self.client.force_login(self.customer)
        from accounts.forms import ProfileForm

        data = {field: getattr(self.customer, field) for field in ProfileForm.Meta.fields}
        data['username'] = 'NORTH-RACE'
        # Simulate a non-cooperating writer after the form/application uniqueness checks.
        from accounts.account_identity import validate_identity

        username_checks = 0

        def racing(field, value, user_id=None):
            nonlocal username_checks
            validate_identity(field, value, user_id)
            if field == 'username':
                username_checks += 1
                if username_checks == 2:
                    User.objects.create(username='north-race', email='race@example.test')
            return value

        with patch('accounts.account_identity.validate_identity', side_effect=racing):
            response = self.client.post(reverse('profile_settings'), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'An account already uses this username.')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.username, 'north')

    def test_admin_constraint_race_keeps_bound_form_and_rolls_back(self):
        self.client.force_login(self.admin)
        data = dict(
            username='new-admin-customer',
            first_name='Draft Name',
            last_name='',
            email='draft@example.test',
            company=self.group.pk,
            role='customer',
        )
        from accounts.admin import PortalUserAdmin

        real_save = PortalUserAdmin.save_model
        for direct in (True, False):
            with self.subTest(direct_database_race=direct):

                def racing(model_admin, request, obj, form, change):
                    User.objects.create(username=obj.username.upper(), email='race@example.test')
                    if direct:
                        obj.save()
                    else:
                        real_save(model_admin, request, obj, form, change)

                with patch.object(PortalUserAdmin, 'save_model', racing):
                    response = self.client.post(reverse('admin:accounts_user_add'), data)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'An account already uses this username.')
                self.assertContains(response, 'Draft Name')
                self.assertFalse(User.objects.filter(username__iexact=data['username']).exists())
                self.assertFalse(OutboundMail.objects.exists())

    def test_email_confirmation_constraint_race_does_not_change_identity(self):
        from django.core import signing
        from accounts.account_identity import validate_identity

        self.customer.pending_email = 'confirmed@example.test'
        self.customer.email_change_token = uuid.uuid4()
        self.customer.save(update_fields=['pending_email', 'email_change_token'])
        token = signing.dumps(
            {
                'user': self.customer.pk,
                'email': self.customer.pending_email,
                'current_email': self.customer.email,
                'change': str(self.customer.email_change_token),
                'auth': self.customer.get_session_auth_hash(),
            },
            salt='email-verification',
        )
        self.client.force_login(self.customer)

        def racing(field, value, user_id=None):
            validate_identity(field, value, user_id)
            User.objects.create(username='confirmation-race', email=value.upper())
            return value

        with patch('accounts.account_identity.validate_identity', side_effect=racing):
            response = self.client.post(reverse('verify_email', args=[token]))
        self.assertEqual(response.status_code, 400)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.email, 'north@example.test')
        self.assertEqual(self.customer.pending_email, 'confirmed@example.test')
