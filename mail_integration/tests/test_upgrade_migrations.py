"""Exercise the release migrations against records from the previous schema."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class UpgradeMigrationTests(TransactionTestCase):
    def test_existing_mail_proofs_tickets_and_timeout_survive_upgrade(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [
            ('mail_integration', '0002_mailboxcursor_seen_uids'),
            ('tickets', '0025_attachment_upload_status_labels'),
            ('accounts', '0009_activitylog'),
        ]
        try:
            executor.migrate(previous)
            apps = executor.loader.project_state(previous).apps
            user = apps.get_model('accounts', 'User').objects.create(username='migration-user', email='old@example.com')
            group = apps.get_model('accounts', 'Company').objects.create(name='Original company')
            ticket = apps.get_model('tickets', 'Ticket').objects.create(
                requester_id=user.pk,
                company_id=group.pk,
                created_by_id=user.pk,
                subject='Historical case',
                scenario='Original description',
                requester_name_at_submission='Original customer',
                company_name_at_submission='Original company',
                requester_priority='normal',
                status='waiting_third_party',
                contact_details={'additional_emails': ['copy@example.com'], 'phone': '11111'},
            )
            explicit_tickets = [
                apps.get_model('tickets', 'Ticket').objects.create(
                    requester_id=user.pk,
                    company_id=group.pk,
                    created_by_id=user.pk,
                    subject='Explicit case contact',
                    scenario='Original description',
                    requester_priority='normal',
                    contact_details={'email': address, 'additional_emails': ['copy@example.com']},
                )
                for address in ['', 'case@example.com']
            ]
            apps.get_model('tickets', 'CasePolicy').objects.create(pk=1, solution_timeout_hours=72)
            apps.get_model('mail_integration', 'EmailProof').objects.create(user_id=user.pk, address=user.email)
            row = apps.get_model('mail_integration', 'OutboundMail').objects.create(
                user_id=user.pk,
                ticket_id=ticket.pk,
                dedup_key='legacy-ack',
                kind='ack',
                recipient=user.email,
                subject='Historical notice',
                body='Original notice',
                rfc_message_id='<legacy@example.com>',
                status='uncertain',
                attempts=3,
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            from ..models import EmailProof, OutboundMail
            from accounts.models import User
            from tickets.models import CasePolicy, Ticket

            upgraded = OutboundMail.objects.get(pk=row.pk)
            self.assertEqual((upgraded.status, upgraded.attempts, upgraded.body), ('uncertain', 3, 'Original notice'))
            self.assertEqual(upgraded.cc, [])
            self.assertIsNone(upgraded.event_id)
            self.assertEqual(Ticket.objects.get(pk=ticket.pk).status, 'waiting_third_party')
            policy = CasePolicy.objects.get(pk=1)
            self.assertEqual(
                (policy.solution_timeout_hours, policy.reminder_stage2_days, policy.reminder_stage3_days), (72, 0, 0)
            )
            self.assertTrue(EmailProof.objects.filter(user_id=user.pk, address='old@example.com').exists())
            User.objects.filter(pk=user.pk).update(email='changed@example.com')
            preserved = Ticket.objects.get(pk=ticket.pk)
            self.assertEqual(
                preserved.contact_details,
                {'email': 'old@example.com', 'additional_emails': ['copy@example.com'], 'phone': '11111'},
            )
            self.assertEqual(preserved.notification_emails, ['old@example.com', 'copy@example.com'])
            for explicit, address in zip(explicit_tickets, ['', 'case@example.com']):
                self.assertEqual(
                    Ticket.objects.get(pk=explicit.pk).contact_details,
                    {'email': address, 'additional_emails': ['copy@example.com']},
                )
        finally:
            MigrationExecutor(connection).migrate(latest)
