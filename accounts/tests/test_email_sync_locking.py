"""PostgreSQL foreign-key checks must not deadlock a confirmed email change."""

from queue import Queue
from threading import Event, Thread
from unittest import skipUnless
from unittest.mock import patch
import uuid

from django.core import signing
from django.db import close_old_connections, connection, connections, transaction
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from mail_integration.models import EmailProof, OutboundMail
from tickets.models import Component
from tickets.workflow import add_message, create_ticket
from ..account_identity import sync_email_contacts
from ..models import Company, User


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL row and foreign-key locks.')
@override_settings(
    PORTAL_MAIL_ENABLED=True,
    MAIL_FROM='no-reply@example.com',
    MAIL_SUPPORT_ADDRESS='support@example.com',
    MAIL_SMTP_HOST='smtp.example.com',
    PORTAL_BASE_URL='https://portal.example.com',
)
class EmailContactLockingTests(TransactionTestCase):
    def test_confirmation_and_concurrent_support_reply_both_commit(self):
        self.assert_concurrent_change()

    def test_admin_username_email_change_and_concurrent_support_reply_both_commit(self):
        self.assert_concurrent_change(admin_change=True)

    def assert_concurrent_change(self, *, admin_change=False):
        customer = User.objects.create_user(
            'locking-customer',
            password='current-password',
            first_name='Customer',
            email='original@example.com',
            must_change_password=False,
            company=Company.objects.create(name='Locking example'),
            pending_email='replacement@example.com',
            email_change_token=uuid.uuid4(),
        )
        staff = User.objects.create_user(
            'locking-staff',
            password='staff-password',
            email='staff@example.com',
            is_superuser=True,
            is_staff=True,
            must_change_password=False,
        )
        EmailProof.objects.create(user=customer, address=customer.email)
        with override_settings(PORTAL_MAIL_ENABLED=False):
            ticket = create_ticket(
                customer,
                customer,
                'Concurrent email change',
                Component.objects.create(name='Locking example'),
                'Example issue',
                '',
                '',
                None,
                'normal',
            )
        token = signing.dumps(
            {
                'user': customer.pk,
                'email': customer.pending_email,
                'current_email': customer.email,
                'change': str(customer.email_change_token),
                'auth': customer.get_session_auth_hash(),
            },
            salt='email-verification',
        )
        client = Client()
        if admin_change:
            admin = User.objects.create_superuser(
                'locking-admin', 'admin@example.com', 'admin-password', must_change_password=False
            )
            client.force_login(admin)
        else:
            client.force_login(customer)
        identity_locked, reply_written, allow_commit = Event(), Event(), Event()
        errors, responses = Queue(), Queue()

        def wait(event):
            if not event.wait(6):
                raise AssertionError('Concurrent email-change test did not reach its next barrier.')

        def synchronize(user, previous_address):
            identity_locked.set()
            wait(reply_written)
            allow_commit.set()
            return sync_email_contacts(user, previous_address)

        def confirm():
            if admin_change:
                response = client.post(
                    reverse('admin:accounts_user_change', args=[customer.pk]),
                    {
                        'username': 'renamed-customer',
                        'first_name': 'Customer',
                        'last_name': '',
                        'email': 'replacement@example.com',
                        'role': 'customer',
                        'is_active': 'on',
                        'company': customer.company_id,
                        'date_joined_0': '2026-01-01',
                        'date_joined_1': '00:00:00',
                        '_save': 'Save',
                    },
                )
            else:
                response = client.post(reverse('verify_email', kwargs={'token': token}))
            responses.put(response.status_code)

        def reply():
            wait(identity_locked)
            with transaction.atomic():
                add_message(staff, ticket.pk, 'Concurrent support reply', 'public')
                reply_written.set()
                wait(allow_commit)

        def run(action):
            close_old_connections()
            try:
                with connections['default'].cursor() as cursor:
                    cursor.execute("SET statement_timeout = '8s'")
                    cursor.execute("SET lock_timeout = '5s'")
                action()
            except Exception as error:
                errors.put(error)
            finally:
                connections['default'].close()

        with patch('accounts.account_identity.sync_email_contacts', side_effect=synchronize):
            threads = [Thread(target=run, args=(action,), daemon=True) for action in (confirm, reply)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(15)
        self.assertFalse(any(thread.is_alive() for thread in threads), 'Concurrent requests did not finish.')
        self.assertTrue(errors.empty(), list(errors.queue))
        self.assertEqual(responses.get_nowait(), 302)
        customer.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(customer.email, 'replacement@example.com')
        self.assertEqual(customer.username, 'renamed-customer' if admin_change else 'locking-customer')
        self.assertEqual(ticket.contact_email, customer.email)
        self.assertTrue(ticket.messages.filter(body='Concurrent support reply').exists())
        row = OutboundMail.objects.get(ticket=ticket, audience='customer', event__kind='public_reply')
        self.assertEqual((row.status, row.recipient), ('pending', customer.email))
