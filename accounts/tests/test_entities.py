from unittest.mock import patch

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from tickets.models import Ticket
from ..forms import CompanyAdminForm, PortalUserChangeForm, PortalUserCreationForm, ProfileForm
from ..models import ActivityLog, Company, Entity, User


@override_settings(PORTAL_MAIL_ENABLED=False)
class EntityAccountTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name='Entity customer')
        cls.other_company = Company.objects.create(name='Other entity customer')
        cls.entity = Entity.objects.create(company=cls.company, name='Main office')
        cls.second = Entity.objects.create(company=cls.company, name='Branch office')
        cls.inactive = Entity.objects.create(company=cls.company, name='Retired office', active=False)
        cls.outsider = Entity.objects.create(company=cls.other_company, name='Other office')
        cls.admin = User.objects.create_superuser(
            'entity-admin', email='admin@example.com', password='password', must_change_password=False
        )
        cls.customer = User.objects.create_user(
            'entity-customer',
            first_name='Customer',
            email='customer@example.com',
            company=cls.company,
            must_change_password=False,
        )
        cls.other_customer = User.objects.create_user(
            'other-customer',
            first_name='Other',
            email='other@example.com',
            company=cls.other_company,
            must_change_password=False,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def company_data(self, *, company=None, entities=None, **overrides):
        company = company or self.company
        entities = list(company.entities.all()) if entities is None else entities
        data = {
            'name': company.name,
            'entities-TOTAL_FORMS': str(len(entities)),
            'entities-INITIAL_FORMS': str(sum(bool(entity.pk) for entity in entities)),
            'entities-MIN_NUM_FORMS': '0',
            'entities-MAX_NUM_FORMS': '1000',
            '_save': 'Save',
        }
        for index, entity in enumerate(entities):
            data.update(
                {
                    f'entities-{index}-id': entity.pk or '',
                    f'entities-{index}-company': company.pk,
                    f'entities-{index}-name': entity.name,
                }
            )
            if entity.active:
                data[f'entities-{index}-active'] = 'on'
        return {**data, **overrides}

    def update_account(self, **overrides):
        return {
            'username': self.customer.username,
            'first_name': self.customer.first_name,
            'email': self.customer.email,
            'company': self.company.pk,
            'role': 'customer',
            'is_active': 'on',
            'date_joined_0': '2026-01-01',
            'date_joined_1': '00:00:00',
            '_save': 'Save',
            **overrides,
        }

    def ticket(self):
        return Ticket.objects.create(
            requester=self.customer,
            created_by=self.customer,
            company=self.company,
            entity=self.entity,
            entity_name_at_submission=self.entity.name,
            requester_name_at_submission='Customer',
            company_name_at_submission=self.company.name,
            subject='Entity history',
            scenario='Issue',
            requester_priority='normal',
        )

    def test_profile_company_authorises_all_current_and_future_active_entities(self):
        self.assertQuerySetEqual(self.customer.support_companies(), [self.company])
        self.assertQuerySetEqual(self.customer.support_entities().filter(is_parent=False), [self.second, self.entity])
        future = Entity.objects.create(company=self.company, name='New office')
        self.assertQuerySetEqual(
            self.customer.support_entities().filter(is_parent=False), [self.second, self.entity, future]
        )
        self.assertFalse(self.customer.support_entities(self.other_company.pk).exists())

    def test_support_companies_ignores_grants_and_filters_to_profile_company(self):
        self.customer.allowed_companies.add(self.company, self.other_company)
        self.assertQuerySetEqual(self.customer.support_companies(), [self.company])
        self.assertFalse(self.customer.support_entities(self.other_company.pk).exists())
        self.customer.company = None
        self.customer.save(update_fields=['company'])
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.support_entities().exists())
        self.assertFalse(self.customer.support_companies().exists())
        self.assertFalse(self.customer.support_entities(self.other_company.pk).exists())
        self.assertFalse(User(company=self.company).support_companies().exists())
        self.assertFalse(User(company=self.company).support_entities().exists())

    def test_company_admin_does_not_change_existing_company_grants(self):
        self.other_customer.allowed_companies.add(self.company)
        url = reverse('admin:accounts_company_change', args=[self.company.pk])
        response = self.client.post(url, self.company_data(name='Renamed group'))
        self.assertEqual(response.status_code, 302)
        self.assertQuerySetEqual(self.other_customer.support_companies(), [self.other_company])
        self.assertFalse(self.other_customer.support_entities(self.company.pk).exists())
        self.assertEqual(self.other_customer.company_id, self.other_company.pk)
        self.assertTrue(self.other_customer.allowed_companies.filter(pk=self.company.pk).exists())

    def test_company_admin_creates_company_entities_without_grant_controls(self):
        response = self.client.post(
            reverse('admin:accounts_company_add'),
            {
                'name': 'New group',
                'entities-TOTAL_FORMS': '1',
                'entities-INITIAL_FORMS': '0',
                'entities-MIN_NUM_FORMS': '0',
                'entities-MAX_NUM_FORMS': '1000',
                'entities-0-name': 'New company',
                'entities-0-active': 'on',
                '_save': 'Save',
            },
        )
        self.assertEqual(response.status_code, 302)
        company = Company.objects.get(name='New group')
        self.assertEqual(company.entities.get(is_parent=False).name, 'New company')
        self.assertFalse(self.customer.allowed_companies.exists())

    def test_company_admin_creates_renames_and_deactivates_inline_entities(self):
        url = reverse('admin:accounts_company_change', args=[self.company.pk])
        entities = list(self.company.entities.all()) + [Entity(company=self.company, name='New entity')]
        response = self.client.post(url, self.company_data(entities=entities))
        self.assertEqual(response.status_code, 302)
        entity = Entity.objects.get(name='New entity')
        entities = list(self.company.entities.all())
        index = next(index for index, item in enumerate(entities) if item.pk == entity.pk)
        data = self.company_data(entities=entities)
        data[f'entities-{index}-name'] = 'Renamed entity'
        del data[f'entities-{index}-active']
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        entity.refresh_from_db()
        self.assertEqual((entity.name, entity.company_id, entity.active), ('Renamed entity', self.company.pk, False))
        self.assertFalse(self.customer.support_entities().filter(pk=entity.pk).exists())

    def test_referenced_inline_cannot_be_deleted_but_unused_inline_can(self):
        self.ticket()
        entities = list(self.company.entities.all())
        index = next(index for index, entity in enumerate(entities) if entity.pk == self.entity.pk)
        data = self.company_data(entities=entities)
        data[f'entities-{index}-DELETE'] = 'on'
        url = reverse('admin:accounts_company_change', args=[self.company.pk])
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['inline_admin_formsets'][0].formset.errors)
        self.assertTrue(Entity.objects.filter(pk=self.entity.pk).exists())
        del data[f'entities-{index}-DELETE']
        index = next(index for index, entity in enumerate(entities) if entity.pk == self.second.pk)
        data[f'entities-{index}-DELETE'] = 'on'
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(Entity.objects.filter(pk=self.second.pk).exists())

    def test_company_form_preserves_existing_grants_and_photo_for_unrelated_partial_edit(self):
        self.other_customer.allowed_companies.add(self.company)
        self.company.photo = b'unchanged-photo'
        self.company.save(update_fields=['photo'])
        form = CompanyAdminForm({'name': 'Renamed company'}, instance=self.company)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.company.refresh_from_db()
        self.assertEqual(bytes(self.company.photo), b'unchanged-photo')
        self.assertTrue(self.other_customer.allowed_companies.filter(pk=self.company.pk).exists())

    def test_admin_creates_user_with_profile_company_and_existing_welcome_flow(self):
        with patch('mail_integration.services.queue_welcome') as welcome:
            response = self.client.post(
                reverse('admin:accounts_user_add'),
                {
                    'username': 'new-entity-customer',
                    'first_name': 'New',
                    'last_name': 'Customer',
                    'email': 'new@example.com',
                    'company': self.company.pk,
                    'role': 'customer',
                    '_save': 'Save',
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'admin/accounts/initial_password.html')
        user = User.objects.get(username='new-entity-customer')
        self.assertQuerySetEqual(user.support_entities().filter(is_parent=False), [self.second, self.entity])
        self.assertTrue(user.check_password(response.context['initial_password']))
        self.assertEqual(user.role, 'customer')
        welcome.assert_called_once()

    def test_admin_user_edit_preserves_existing_grants_identity_password_and_role(self):
        self.customer.allowed_companies.add(self.other_company)
        original_password = self.customer.password
        response = self.client.post(
            reverse('admin:accounts_user_change', args=[self.customer.pk]), self.update_account(last_name='Updated')
        )
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertQuerySetEqual(self.customer.allowed_companies.all(), [self.other_company])
        self.assertEqual(
            (self.customer.email, self.customer.password, self.customer.role),
            ('customer@example.com', original_password, 'customer'),
        )
        for form in (
            PortalUserCreationForm(),
            PortalUserChangeForm(instance=self.customer),
            ProfileForm(instance=self.customer),
        ):
            self.assertNotIn('allowed_companies', form.fields)
            self.assertNotIn('allowed_entities', form.fields)

    def test_admin_cannot_clear_customer_group(self):
        response = self.client.post(
            reverse('admin:accounts_user_change', args=[self.customer.pk]), self.update_account(company='')
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Assign this customer to a group.')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.company.pk)

    def test_group_cannot_be_deleted_until_assigned_users_are_reassigned(self):
        company = Company.objects.create(name='Assigned group without cases')
        self.customer.company = company
        self.customer.save(update_fields=['company'])
        with self.assertRaises(ProtectedError):
            company.delete()
        self.customer.company = self.other_company
        self.customer.save(update_fields=['company'])
        parent = company.entities.get(is_parent=True)
        company.delete()
        self.assertFalse(Entity.objects.filter(pk=parent.pk).exists())

    def test_group_list_counts_parent_and_all_subsidiaries_and_sorts_with_filters(self):
        parent_only = Company.objects.create(name='Parent only', archived=True)
        url = reverse('admin:accounts_company_changelist')
        response = self.client.get(url)
        self.assertContains(response, 'Total companies')
        column = response.context['cl'].list_display.index('company_count')
        for count in (1, 2, 4):
            self.assertContains(response, f'<td class="field-company_count">{count}</td>', count=1, html=True)
        ordered = self.client.get(url, {'o': str(column)})
        self.assertEqual(list(ordered.context['cl'].result_list), [parent_only, self.other_company, self.company])
        active = self.client.get(url, {'o': f'-{column}', 'archived__exact': '0'})
        self.assertEqual(list(active.context['cl'].result_list), [self.company, self.other_company])

    def test_group_user_totals_link_to_assigned_accounts_and_sort_independently(self):
        empty = Company.objects.create(name='No assignments')
        inactive = User.objects.create_user('inactive-member', company=self.company, is_active=False)
        self.other_customer.allowed_companies.add(self.company)
        Company.objects.filter(pk=self.other_company.pk).update(archived=True)
        url = reverse('admin:accounts_company_changelist')
        response = self.client.get(url)
        self.assertContains(response, 'Total users')
        column = response.context['cl'].list_display.index('user_count')
        ordered = self.client.get(url, {'o': str(column)})
        self.assertEqual(list(ordered.context['cl'].result_list), [empty, self.other_company, self.company])
        self.assertContains(ordered, '<td class="field-company_count">4</td>', html=True)
        for group, users in (
            (empty, []),
            (self.other_company, [self.other_customer]),
            (self.company, [self.customer, inactive]),
        ):
            with self.subTest(group=group.name):
                link = reverse('admin:accounts_user_changelist', query={'company__id__exact': group.pk})
                self.assertContains(
                    ordered,
                    f'<a href="{link}" aria-label="Users in {group.name} ({len(users)})">{len(users)}</a>',
                    html=True,
                )
                listing = self.client.get(link)
                self.assertCountEqual(listing.context['cl'].result_list, users)
                active = self.client.get(f'{link}&is_active__exact=1')
                self.assertCountEqual(active.context['cl'].result_list, [user for user in users if user.is_active])

    def test_group_list_matches_user_active_icons_and_keeps_actions_separate(self):
        Company.objects.filter(pk=self.other_company.pk).update(archived=True)
        User.objects.filter(pk=self.other_customer.pk).update(is_active=False)
        users = self.client.get(reverse('admin:accounts_user_changelist'))
        url = reverse('admin:accounts_company_changelist')
        response = self.client.get(url)
        self.assertContains(response, 'column-is_active')
        self.assertContains(response, 'column-group_action')
        self.assertContains(response, 'data-filter-title="active"')
        self.assertContains(response, 'href="?archived__exact=0">Yes</a>')
        self.assertContains(response, 'href="?archived__exact=1">No</a>')
        self.assertContains(response, 'Archive group')
        self.assertContains(response, 'Restore group')
        for value, group, icon, alt in (('0', self.company, 'yes', 'True'), ('1', self.other_company, 'no', 'False')):
            with self.subTest(archived=value):
                filtered = self.client.get(url, {'archived__exact': value})
                self.assertEqual(list(filtered.context['cl'].result_list), [group])
                cell = f'<td class="field-is_active"><img src="/static/admin/img/icon-{icon}.svg" alt="{alt}"></td>'
                self.assertContains(users, cell, html=True)
                self.assertContains(filtered, cell, html=True)
                change = self.client.get(reverse('admin:accounts_company_change', args=[group.pk]))
                self.assertContains(change, f'admin/img/icon-{icon}.svg" alt="{alt}"')

    def test_archive_and_restore_from_admin_preserves_users_companies_and_history(self):
        case = self.ticket()
        companies = list(self.company.entities.values_list('pk', 'active'))
        change = reverse('admin:accounts_company_change', args=[self.company.pk])
        status = reverse('admin:accounts_company_status', args=[self.company.pk])
        groups = reverse('admin:accounts_company_changelist')
        self.assertContains(self.client.get(change), 'Archive group')
        self.assertContains(self.client.get(status), 'Existing accounts')
        selected = {'_selected_action': [self.company.pk], 'action': 'archive_groups'}
        self.assertContains(self.client.post(groups, selected), self.company.name)
        self.company.refresh_from_db()
        self.assertFalse(self.company.archived)
        self.assertRedirects(self.client.post(groups, {**selected, 'confirm': 'Archive'}), groups)
        self.assertContains(self.client.get(change), 'Restore group')
        self.assertContains(self.client.get(groups, {'archived__exact': '1'}), self.company.name)
        self.assertFalse(self.customer.support_entities().exists())
        self.assertNotIn(self.company, PortalUserCreationForm().fields['company'].queryset)
        self.assertNotIn(self.company, PortalUserChangeForm(instance=self.other_customer).fields['company'].queryset)
        user_edit = reverse('admin:accounts_user_change', args=[self.customer.pk])
        self.assertContains(self.client.get(user_edit), '(archived)')
        self.assertEqual(self.client.post(user_edit, self.update_account(first_name='Edited')).status_code, 302)
        self.customer.refresh_from_db()
        self.assertEqual((self.customer.company_id, self.customer.first_name), (self.company.pk, 'Edited'))
        self.assertEqual(
            self.client.post(groups, {**selected, 'action': 'restore_groups', 'confirm': 'Restore'}).status_code, 302
        )
        self.assertIn(self.company, PortalUserCreationForm().fields['company'].queryset)
        self.assertEqual(list(self.company.entities.values_list('pk', 'active')), companies)
        case.refresh_from_db()
        self.assertEqual((case.company_id, case.entity_id), (self.company.pk, self.entity.pk))
        self.assertCountEqual(
            ActivityLog.objects.filter(
                actor=self.admin, target_type='company', target_id=str(self.company.pk)
            ).values_list('action', flat=True),
            ['company_archived', 'company_restored'],
        )

    def test_unused_group_delete_previews_and_removes_its_companies_only(self):
        group = Company.objects.create(name='Temporary group', archived=True)
        Entity.objects.create(company=group, name='Inactive branch', active=False)
        url = reverse('admin:accounts_company_delete', args=[group.pk])
        self.assertContains(self.client.get(url), 'Inactive branch')
        self.assertTrue(group.entities.filter(is_parent=True).exists())
        self.assertEqual(self.client.post(url, {'post': 'yes'}).status_code, 302)
        self.assertFalse(Company.objects.filter(pk=group.pk).exists())
        self.assertFalse(Entity.objects.filter(company_id=group.pk).exists())
        self.assertTrue(self.company.entities.filter(is_parent=True).exists())
        self.assertTrue(
            ActivityLog.objects.filter(action='company_deleted', actor=self.admin, target_id=str(group.pk)).exists()
        )

    def test_delete_protects_users_grants_and_archived_cases_including_mixed_selections(self):
        from django.utils import timezone

        case = self.ticket()
        Ticket.objects.filter(pk=case.pk).update(archived_at=timezone.now())
        unused = Company.objects.create(name='Keep if batch fails')
        self.customer.allowed_companies.add(unused)
        for group in (self.other_company, unused):
            url = reverse('admin:accounts_company_delete', args=[group.pk])
            self.assertContains(self.client.post(url, {'post': 'yes'}), 'Archive the group')
        self.assertTrue(self.customer.allowed_companies.filter(pk=unused.pk).exists())
        from django.db import transaction

        with self.assertRaises(ProtectedError), transaction.atomic():
            Company.objects.filter(pk=unused.pk).delete()
        self.customer.allowed_companies.clear()
        self.customer.company = self.other_company
        self.customer.save(update_fields=['company'])
        groups = reverse('admin:accounts_company_changelist')
        data = {'action': 'delete_selected', '_selected_action': [self.company.pk, unused.pk], 'post': 'yes'}
        self.assertContains(self.client.post(groups, data), 'Archive the group')
        self.assertTrue(Company.objects.filter(pk=unused.pk).exists())
        case.refresh_from_db()
        self.assertEqual(case.entity_id, self.entity.pk)
        self.assertFalse(ActivityLog.objects.filter(action='company_deleted').exists())

    def test_bulk_archive_and_delete_only_for_administrators(self):
        groups = reverse('admin:accounts_company_changelist')
        ids = [Company.objects.create(name=f'Unused {i}').pk for i in range(2)]
        data = {'action': 'archive_groups', '_selected_action': ids, 'confirm': 'Archive'}
        self.client.force_login(self.customer)
        self.assertEqual(self.client.post(groups, data).status_code, 302)
        self.assertEqual(
            self.client.post(reverse('admin:accounts_company_delete', args=[ids[0]]), {'post': 'yes'}).status_code, 302
        )
        self.assertEqual(Company.available().filter(pk__in=ids).count(), 2)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(groups, data).status_code, 302)
        self.assertEqual(Company.objects.filter(pk__in=ids, archived=True).count(), 2)
        self.assertEqual(
            self.client.post(groups, {'action': 'delete_selected', '_selected_action': ids, 'post': 'yes'}).status_code,
            302,
        )
        self.assertFalse(Company.objects.filter(pk__in=ids).exists())
        self.assertFalse(Entity.objects.filter(company_id__in=ids).exists())

    def test_archive_requires_csrf_and_confirmed_action_is_idempotent(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        url = reverse('admin:accounts_company_changelist')
        data = {'action': 'archive_groups', '_selected_action': self.company.pk, 'confirm': 'Archive'}
        self.assertEqual(client.post(url, data).status_code, 403)
        preview = client.get(reverse('admin:accounts_company_status', args=[self.company.pk]))
        self.assertContains(preview, f'action="{url}"')
        self.assertContains(preview, 'name="action" value="archive_groups"')
        self.assertContains(preview, f'name="_selected_action" value="{self.company.pk}"')
        data['csrfmiddlewaretoken'] = client.cookies['csrftoken'].value
        for _ in range(2):
            self.assertEqual(client.post(url, data).status_code, 302)
        self.assertEqual(ActivityLog.objects.filter(action='company_archived').count(), 1)

    def test_customer_profile_displays_assigned_group_without_an_edit_control(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse('profile_settings'))
        self.assertContains(response, 'Assigned group')
        self.assertContains(response, self.company.name)
        self.assertNotContains(response, 'name="company"')

    def test_profile_cannot_change_company_or_grants(self):
        self.customer.allowed_companies.add(self.other_company)
        self.client.force_login(self.customer)
        data = {field: getattr(self.customer, field) for field in ProfileForm.Meta.fields}
        data.update(company=self.other_company.pk, allowed_companies=[], allowed_entities=[self.outsider.pk])
        response = self.client.post(reverse('profile_settings'), data)
        self.assertEqual(response.status_code, 302)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.company_id, self.company.pk)
        self.assertQuerySetEqual(self.customer.allowed_companies.all(), [self.other_company])

    def test_company_admin_is_the_only_entity_management_page(self):
        response = self.client.get(reverse('admin:accounts_company_change', args=[self.company.pk]))
        self.assertNotContains(response, 'Additional authorised customers')
        self.assertNotContains(response, 'authorised_customers')
        self.assertContains(response, 'id_entities-0-name')
        self.assertContains(response, 'Group photo')
        self.assertFalse(admin.site.is_registered(Entity))
        for url in (reverse('admin:accounts_user_add'), reverse('admin:accounts_user_change', args=[self.customer.pk])):
            self.assertNotContains(self.client.get(url), 'entity-admin.js')

    def test_only_admin_can_manage_groups_and_companies(self):
        staff = User.objects.create_user('entity-staff', is_staff=True, must_change_password=False)
        for user in (self.customer, staff):
            self.client.force_login(user)
            url = reverse('admin:accounts_company_change', args=[self.company.pk])
            self.assertEqual(self.client.get(url).status_code, 302)
            self.assertEqual(self.client.post(url, self.company_data(name='Forbidden')).status_code, 302)
        self.company.refresh_from_db()
        self.assertEqual(self.company.name, 'Entity customer')

    def test_admin_parent_is_independent_and_protected(self):
        group = Company.objects.create(name='Head office')
        parent = group.entities.get(is_parent=True)
        self.assertEqual(parent.name, group.name)
        url = reverse('admin:accounts_company_change', args=[group.pk])
        data = self.company_data(company=group, name='New group name')
        data.update({'entities-0-name': 'Parent Ltd', 'entities-0-DELETE': 'on'})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        parent.refresh_from_db()
        group.refresh_from_db()
        self.assertEqual((parent.name, group.name), ('Parent Ltd', 'New group name'))
        from django.db import transaction, IntegrityError

        with self.assertRaises(ProtectedError), transaction.atomic():
            parent.delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Entity.objects.create(company=group, name=" parent LTD ")
        data = self.company_data(company=group, entities=[parent, Entity(name=' parent ltd ')])
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(group.entities.count(), 1)

    def test_entity_name_is_unique_per_company(self):
        with self.assertRaises(ValidationError):
            Entity(company=self.company, name=self.entity.name).full_clean()
        Entity(company=self.other_company, name=self.entity.name).full_clean()

    def test_case_entity_protects_delete_and_company_move_and_survives_rename(self):
        ticket = self.ticket()
        with self.assertRaises(ProtectedError):
            self.entity.delete()
        self.entity.company = self.other_company
        with self.assertRaisesMessage(ValidationError, 'cannot change group'):
            self.entity.full_clean()
        self.entity.company = self.company
        self.entity.name, self.entity.active = 'New office name', False
        self.entity.full_clean()
        self.entity.save()
        ticket.refresh_from_db()
        self.assertEqual((ticket.entity_id, ticket.entity_name_at_submission), (self.entity.pk, 'Main office'))
        with self.assertRaises(ProtectedError):
            self.company.delete()
