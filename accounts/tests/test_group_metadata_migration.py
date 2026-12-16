from django.contrib.auth.models import Permission
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class GroupMetadataMigrationTests(TransactionTestCase):
    def test_permission_labels_change_without_rewriting_identity_and_reverse(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [
            ("accounts", "0012_user_allowed_companies"),
            ("tickets", "0028_ticket_entity"),
        ]
        legacy_names = {
            "add_company": "Can add company",
            "change_company": "Can change company",
            "delete_company": "Can delete company",
            "view_company": "Can view company",
            "add_entity": "Can add entity",
            "change_entity": "Can change entity",
            "delete_entity": "Can delete entity",
            "view_entity": "Can view entity",
        }
        renamed_names = {
            "add_company": "Can add group",
            "change_company": "Can change group",
            "delete_company": "Can delete group",
            "view_company": "Can view group",
            "add_entity": "Can add company",
            "change_entity": "Can change company",
            "delete_entity": "Can delete company",
            "view_entity": "Can view company",
        }
        try:
            executor.migrate(previous)
            permissions = {
                permission.codename: permission
                for permission in Permission.objects.filter(
                    content_type__app_label="accounts",
                    content_type__model__in=("company", "entity"),
                )
            }
            role_permission = Permission.objects.get(
                content_type__app_label="auth", codename="add_group"
            )
            identity = {
                codename: (permission.pk, permission.codename)
                for codename, permission in permissions.items()
            }
            role_identity = (role_permission.pk, role_permission.codename, role_permission.name)
            for codename, name in legacy_names.items():
                permissions[codename].name = name
                permissions[codename].save(update_fields=["name"])

            MigrationExecutor(connection).migrate(latest)
            permissions = Permission.objects.in_bulk([permission.pk for permission in permissions.values()])
            self.assertEqual(
                {permission.codename: permission.name for permission in permissions.values()},
                renamed_names,
            )
            self.assertEqual(
                {permission.codename: (permission.pk, permission.codename) for permission in permissions.values()},
                identity,
            )
            role_permission.refresh_from_db()
            self.assertEqual(
                (role_permission.pk, role_permission.codename, role_permission.name),
                role_identity,
            )

            MigrationExecutor(connection).migrate(previous)
            permissions = Permission.objects.in_bulk(permissions)
            self.assertEqual(
                {permission.codename: permission.name for permission in permissions.values()},
                legacy_names,
            )
        finally:
            MigrationExecutor(connection).migrate(latest)
