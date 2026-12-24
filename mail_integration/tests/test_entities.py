from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Company, Entity, User
from tickets.models import Component, Ticket
from tickets.workflow import create_ticket
from ..inbound import accept, ingest
from ..models import OutboundMail


@override_settings(PORTAL_MAIL_ENABLED=False)
class InboundEntityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name='Inbound company')
        cls.customer = User.objects.create_user(
            'inbound-customer',
            first_name='Customer',
            email='customer@example.com',
            company=cls.company,
            must_change_password=False,
        )
        cls.reviewer = User.objects.create_user('reviewer', is_superuser=True, must_change_password=False)
        cls.first = Entity.objects.create(company=cls.company, name='Entity One')
        cls.second = Entity.objects.create(company=cls.company, name='Entity Two')
        cls.inactive = Entity.objects.create(company=cls.company, name='Inactive entity', active=False)
        cls.additional_company = Company.objects.create(name='Authorised company')
        cls.additional_entity = Entity.objects.create(company=cls.additional_company, name='Additional entity')
        cls.foreign = Entity.objects.create(
            company=Company.objects.create(name='Other company'), name='Other company entity'
        )
        cls.customer.allowed_companies.add(cls.additional_company)
        cls.component = Component.objects.filter(active=True, is_fallback=True).first()

    def setUp(self):
        self.client.force_login(self.reviewer)
        self.row = ingest(
            b'From: customer@example.com\r\nSubject: Entity support\r\n\r\nPlease investigate.', 'entities'
        )
        self.url = reverse('review_email', args=[self.row.pk])

    def submit(self, **values):
        return self.client.post(
            self.url,
            {
                'requester': self.customer.pk,
                'body': 'Please investigate.',
                'confirmed': 'on',
                'action': 'accept',
                **values,
            },
        )

    def test_review_has_a_case_company_selector(self):
        response = self.client.get(self.url)
        self.assertIn('company', response.context['form'].fields)
        self.assertEqual(response.context['form']['company'].value(), self.company.pk)
        self.assertSetEqual(
            set(response.context['form'].fields['company'].queryset),
            {self.company, self.additional_company, self.foreign.company},
        )

    def test_review_options_contain_all_groups_and_active_entities(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context['form'].fields['entity'].queryset.filter(is_parent=False)), [self.first, self.second]
        )
        self.assertEqual(response.context['form']['entity'].value(), self.company.entities.get(is_parent=True).pk)
        options = response.context['company_options'][str(self.customer.pk)]
        self.assertEqual(options['default_company'], self.company.pk)
        companies = {company['id']: company for company in options['companies']}
        self.assertSetEqual(set(companies), {self.company.pk, self.additional_company.pk, self.foreign.company.pk})
        for group in (self.company, self.additional_company, self.foreign.company):
            choices = companies[group.pk]['entities']
            self.assertEqual(
                [item['id'] for item in choices if item['parent']], [group.entities.get(is_parent=True).pk]
            )
            self.assertCountEqual(
                [item['id'] for item in choices], group.entities.filter(active=True).values_list('pk', flat=True)
            )
        self.assertNotIn(str(self.reviewer.pk), response.context['company_options'])
        self.assertContains(response, 'review-entity.js')

    def test_archived_group_excluded_from_new_mail_cases(self):
        Company.objects.filter(pk=self.company.pk).update(archived=True)
        response = self.client.get(self.url)
        choices = response.context['company_options'][str(self.customer.pk)]['companies']
        self.assertIsNone(response.context['company_options'][str(self.customer.pk)]['default_company'])
        self.assertIsNone(response.context['form']['company'].value())
        self.assertNotIn(self.company.pk, [item['id'] for item in choices])
        self.assertNotIn(self.company, response.context['form'].fields['company'].queryset)
        self.assertEqual(self.submit(company=self.company.pk, entity=self.first.pk).status_code, 200)
        self.assertEqual(self.submit().status_code, 200)
        self.assertFalse(Ticket.objects.exists())
        self.row.refresh_from_db()
        self.assertEqual(self.row.status, 'review')

    def test_selected_entity_is_used_for_new_case(self):
        response = self.submit(entity=self.second.pk)
        self.row.refresh_from_db()
        self.assertRedirects(
            response, reverse('ticket_detail', args=[self.row.ticket_id]), fetch_redirect_response=False
        )
        self.assertEqual(self.row.ticket.entity, self.second)
        self.assertEqual(self.row.ticket.entity_name_at_submission, self.second.name)
        self.assertEqual(self.row.reviewed_by, self.reviewer)
        self.assertFalse(OutboundMail.objects.exists())

    def test_support_can_select_any_company_without_changing_profile(self):
        response = self.submit(company=self.foreign.company.pk, entity=self.foreign.pk)
        self.assertEqual(response.status_code, 302)
        self.row.refresh_from_db()
        self.customer.refresh_from_db()
        self.assertEqual(self.row.ticket.company, self.foreign.company)
        self.assertEqual(self.row.ticket.company_name_at_submission, self.foreign.company.name)
        self.assertEqual(self.row.ticket.entity, self.foreign)
        self.assertEqual(self.customer.company, self.company)

    def test_invalid_mismatched_and_inactive_entities_are_rejected(self):
        for values, field in [
            ({'company': 'invalid', 'entity': self.first.pk}, 'company'),
            ({'company': self.additional_company.pk, 'entity': self.first.pk}, 'entity'),
            ({'company': self.company.pk, 'entity': self.inactive.pk}, 'entity'),
        ]:
            with self.subTest(values=values):
                response = self.submit(**values)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context['form'].errors)
                self.row.refresh_from_db()
                self.assertEqual(self.row.status, 'review')
                self.assertFalse(Ticket.objects.exists())

    def test_support_group_choice_is_not_limited_by_requester_grants(self):
        customer = User.objects.create_user('other-customer', first_name='Other', company=self.company)
        response = self.submit(requester=customer.pk, company=self.foreign.company.pk, entity=self.foreign.pk)
        self.assertEqual(response.status_code, 302)
        self.row.refresh_from_db()
        self.assertEqual(self.row.ticket.requester, customer)
        self.assertEqual(self.row.ticket.company, self.foreign.company)
        self.assertEqual(self.row.ticket.entity, self.foreign)

    def test_blank_entity_creates_group_self_case(self):
        response = self.submit(company=self.company.pk)
        self.assertEqual(response.status_code, 302)
        self.row.refresh_from_db()
        self.assertTrue(self.row.ticket.entity.is_parent)
        self.assertEqual(self.row.ticket.entity_name_at_submission, self.company.name)
        self.assertEqual(self.row.ticket.company, self.company)

    def test_forged_inactive_and_cross_company_entities_are_rejected(self):
        for entity_id in [self.inactive.pk, self.additional_entity.pk, self.foreign.pk, 'not-an-id']:
            with self.subTest(entity=entity_id):
                response = self.submit(entity=entity_id)
                self.assertEqual(response.status_code, 200)
                self.assertIn('entity', response.context['form'].errors)
                self.row.refresh_from_db()
                self.assertEqual(self.row.status, 'review')
                self.assertFalse(Ticket.objects.exists())

    def test_direct_accept_requires_reviewer_authorization(self):
        with self.assertRaises(PermissionDenied):
            accept(self.row.pk, self.customer, reviewer=self.customer, company=self.company)
        self.row.refresh_from_db()
        self.assertEqual(self.row.status, 'review')
        self.assertFalse(Ticket.objects.exists())

    def test_sole_active_entity_is_not_auto_selected_when_post_omits_it(self):
        self.second.active = False
        self.second.save(update_fields=['active'])
        response = self.client.get(self.url)
        self.assertEqual(response.context['form']['entity'].value(), self.company.entities.get(is_parent=True).pk)
        self.assertEqual(self.submit(company=self.company.pk).status_code, 302)
        self.row.refresh_from_db()
        self.assertTrue(self.row.ticket.entity.is_parent)
        self.assertEqual(self.row.ticket.entity_name_at_submission, self.company.name)

    def test_company_without_entities_allows_group_self_case(self):
        company = Company.objects.create(name='Company only')
        self.assertEqual(self.submit(company=company.pk).status_code, 302)
        self.row.refresh_from_db()
        self.assertTrue(self.row.ticket.entity.is_parent)
        self.assertEqual(self.row.ticket.company, company)
        self.assertEqual(self.row.ticket.entity_name_at_submission, company.name)

    def test_only_inactive_entities_still_allow_group_self_case(self):
        self.company.entities.filter(is_parent=False).update(active=False)
        response = self.submit(company=self.company.pk)
        self.assertEqual(response.status_code, 302)
        self.row.refresh_from_db()
        self.assertTrue(self.row.ticket.entity.is_parent)
        self.assertEqual(self.row.ticket.entity_name_at_submission, self.company.name)
        options_response = self.client.get(self.url)
        options = options_response.context['company_options'][str(self.customer.pk)]['companies']
        company = next(option for option in options if option['id'] == self.company.pk)
        self.assertEqual([item['id'] for item in company['entities']], [self.row.ticket.entity_id])

    def test_existing_case_reply_keeps_company_and_entity_after_access_is_removed(self):
        ticket = create_ticket(
            self.reviewer,
            self.customer,
            'Existing entity case',
            self.component,
            'Original problem',
            '',
            '',
            None,
            'normal',
            company=self.additional_company,
            entity=self.additional_entity,
        )
        self.customer.allowed_companies.clear()
        Company.objects.filter(pk=self.additional_company.pk).update(archived=True)
        self.additional_entity.active = False
        self.additional_entity.save(update_fields=['active'])
        response = self.submit(ticket=ticket.pk, company='invalid', entity=self.foreign.pk)
        self.assertEqual(response.status_code, 302)
        self.row.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(self.row.ticket, ticket)
        self.assertEqual(ticket.company, self.additional_company)
        self.assertEqual(ticket.entity, self.additional_entity)
        self.assertEqual(self.row.message.body, 'Please investigate.')
        self.assertEqual(Ticket.objects.count(), 1)
