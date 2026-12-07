import json

from django.contrib.auth.models import Group, Permission
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.test import RequestFactory, TestCase
from django.utils import timezone

from .audit import current_actor
from .models import ActivityLog, Company, User


class IdentityAuditTests(TestCase):
    def setUp(self):
        token = current_actor.set(None)
        self.addCleanup(current_actor.reset, token)
        self.actor = User.objects.create_user('audit-admin', is_superuser=True)
        self.user = User.objects.create_user('audit-customer', password='old-password')
        ActivityLog.objects.all().delete()

    def test_account_changes_use_saved_fields_and_current_actor(self):
        current_actor.set(self.actor)
        self.user.email = 'customer@example.com'
        self.user.first_name = 'Not saved yet'
        self.user.save(update_fields=['email'])
        event = ActivityLog.objects.get()
        self.assertEqual(event.action, 'account_updated')
        self.assertEqual(event.actor, self.actor)
        self.assertEqual(event.target_id, str(self.user.pk))
        self.assertEqual(event.details, {'before': {'email': ''}, 'after': {'email': 'customer@example.com'}})
        self.user.last_login = timezone.now()
        self.user.save(update_fields=['last_login'])
        self.assertEqual(ActivityLog.objects.count(), 1)

    def test_password_changes_never_record_passwords_or_hashes(self):
        old_hash = self.user.password
        self.user.set_password('new-secret-password')
        self.user.save(update_fields=['password'])
        event = ActivityLog.objects.get()
        self.assertEqual(event.action, 'password_changed')
        self.assertIsNone(event.actor)
        self.assertEqual(event.details, {})
        payload = json.dumps(event.details)
        for secret in [old_hash, self.user.password, 'new-secret-password']:
            self.assertNotIn(secret, payload)

    def test_account_creation_is_not_attributed_to_the_affected_user(self):
        user = User.objects.create_user('new-account', password='initial-secret')
        event = ActivityLog.objects.get()
        self.assertEqual(event.action, 'account_created')
        self.assertIsNone(event.actor)
        self.assertEqual(event.target_id, str(user.pk))
        self.assertEqual(event.details['after']['username'], 'new-account')
        self.assertNotIn('password', event.details['after'])

    def test_company_photos_are_only_recorded_as_changed(self):
        company = Company.objects.create(name='Before', photo=b'private-photo')
        event = ActivityLog.objects.get()
        self.assertEqual(event.action, 'company_created')
        self.assertEqual(event.details, {'after': {'name': 'Before'}, 'photo_changed': True})
        company.name = 'After'
        company.photo = b'new-private-photo'
        company.save()
        event = ActivityLog.objects.first()
        self.assertEqual(event.action, 'company_updated')
        self.assertEqual(event.details, {'before': {'name': 'Before'}, 'after': {'name': 'After'}, 'photo_changed': True})
        company_id = company.pk
        company.delete()
        event = ActivityLog.objects.first()
        self.assertEqual((event.action, event.target_id), ('company_deleted', str(company_id)))
        self.assertEqual(event.details, {'before': {'name': 'After'}})

    def test_membership_and_direct_permissions_include_reverse_changes(self):
        group = Group.objects.create(name='Audit support')
        permission = Permission.objects.get(content_type__app_label='tickets', codename='export_reports')
        ActivityLog.objects.all().delete()
        self.user.groups.add(group)
        event = ActivityLog.objects.get()
        self.assertEqual(event.details, {'relation': 'groups', 'operation': 'add',
                                        'items': [{'id': group.pk, 'name': group.name}]})
        group.user_set.clear()
        event = ActivityLog.objects.first()
        self.assertEqual((event.target_type, event.target_id), ('group', str(group.pk)))
        self.assertEqual(event.details, {'relation': 'user_set', 'operation': 'clear',
                                        'items': [{'id': self.user.pk, 'name': self.user.username}]})
        self.user.user_permissions.add(permission)
        permission.user_set.remove(self.user)
        event = ActivityLog.objects.first()
        self.assertEqual((event.action, event.target_type), ('permissions_changed', 'permission'))
        self.assertEqual(event.details['operation'], 'remove')
        self.assertEqual(event.details['items'], [{'id': self.user.pk, 'name': self.user.username}])

    def test_group_permission_reverse_clear_and_group_changes_are_recorded(self):
        group = Group.objects.create(name='Before group')
        group.name = 'After group'
        group.save(update_fields=['name'])
        self.assertEqual(ActivityLog.objects.first().details,
                         {'before': {'name': 'Before group'}, 'after': {'name': 'After group'}})
        permission = Permission.objects.get(content_type__app_label='tickets', codename='export_reports')
        permission.group_set.add(group)
        permission.group_set.clear()
        event = ActivityLog.objects.first()
        self.assertEqual(event.details, {'relation': 'group_set', 'operation': 'clear',
                                        'items': [{'id': group.pk, 'name': group.name}]})
        group_id = group.pk
        group.delete()
        event = ActivityLog.objects.first()
        self.assertEqual((event.action, event.target_id), ('group_deleted', str(group_id)))

    def test_deleting_actor_preserves_their_name_and_target_id(self):
        current_actor.set(self.user)
        user_id = self.user.pk
        self.user.delete()
        event = ActivityLog.objects.get()
        self.assertEqual((event.action, event.target_id), ('account_deleted', str(user_id)))
        self.assertIsNone(event.actor_id)
        self.assertEqual(event.actor_name, 'audit-customer')

    def test_auth_events_use_explicit_actor_and_never_copy_credentials(self):
        request = RequestFactory().post('/accounts/login/')
        current_actor.set(self.actor)
        user_logged_in.send(sender=User, request=request, user=self.user)
        self.assertEqual(ActivityLog.objects.first().actor, self.user)
        self.assertEqual(ActivityLog.objects.first().action, 'signed_in')
        user_logged_out.send(sender=User, request=request, user=self.user)
        self.assertEqual(ActivityLog.objects.first().action, 'signed_out')
        request.audit_logout_reason = 'session_expired'
        user_logged_out.send(sender=User, request=request, user=self.user)
        self.assertEqual(ActivityLog.objects.first().action, 'session_expired')
        user_login_failed.send(sender=User, request=request,
                               credentials={'username': 'sensitive-name', 'password': 'secret', 'token': 'private-token'})
        event = ActivityLog.objects.first()
        self.assertEqual((event.action, event.outcome), ('sign_in_failed', 'failure'))
        self.assertIsNone(event.actor)
        self.assertEqual(event.details, {})
