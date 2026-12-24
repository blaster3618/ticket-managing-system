from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class CompanyGrantMigrationTests(TransactionTestCase):
    def test_prior_entity_grants_become_company_grants_without_rewriting_cases(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [('accounts', '0011_entity_user_allowed_entities'), ('tickets', '0028_ticket_entity')]
        try:
            executor.migrate(previous)
            apps = executor.loader.project_state(previous).apps
            Company = apps.get_model('accounts', 'Company')
            Entity = apps.get_model('accounts', 'Entity')
            User = apps.get_model('accounts', 'User')
            Ticket = apps.get_model('tickets', 'Ticket')
            primary = Company.objects.create(name='Primary')
            additional = Company.objects.create(name='Additional')
            first = Entity.objects.create(company=primary, name='First')
            second = Entity.objects.create(company=primary, name='Second')
            retired = Entity.objects.create(company=additional, name='Retired', active=False)
            user = User.objects.create(username='migration-customer', company=primary)
            user.allowed_entities.add(first, second, retired)
            ticket = Ticket.objects.create(
                requester=user,
                created_by=user,
                company=primary,
                entity=first,
                entity_name_at_submission='Historical entity',
                company_name_at_submission='Historical company',
                requester_name_at_submission='Customer',
                subject='Historical case',
                scenario='Issue',
                requester_priority='normal',
            )
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            apps = executor.loader.project_state(latest).apps
            migrated_user = apps.get_model('accounts', 'User').objects.get(pk=user.pk)
            self.assertSetEqual(
                set(migrated_user.allowed_companies.values_list('pk', flat=True)), {primary.pk, additional.pk}
            )
            migrated_ticket = apps.get_model('tickets', 'Ticket').objects.get(pk=ticket.pk)
            self.assertEqual(
                (
                    migrated_ticket.company_id,
                    migrated_ticket.entity_id,
                    migrated_ticket.company_name_at_submission,
                    migrated_ticket.entity_name_at_submission,
                ),
                (primary.pk, first.pk, 'Historical company', 'Historical entity'),
            )
        finally:
            MigrationExecutor(connection).migrate(latest)
