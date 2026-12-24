from copy import deepcopy

from django.test import TestCase
from django.urls import reverse

from accounts.forms import ProfileForm
from accounts.models import Company, User
from ..models import Component, Ticket
from ..workflow import create_ticket


class TicketProfileDetailsTests(TestCase):
    def test_admin_company_rename_updates_table_search_sort_and_current_profile(self):
        company = Company.objects.create(name='Alpha original')
        customer = User.objects.create_user(
            'company-owner',
            first_name='Company owner',
            company=company,
            email='owner@example.com',
            must_change_password=False,
        )
        admin = User.objects.create_superuser(
            'company-admin', email='admin@example.com', password='admin-secret', must_change_password=False
        )
        ticket = Ticket.objects.create(
            requester=customer,
            created_by=customer,
            company=company,
            entity=company.entities.get(is_parent=True),
            company_name_at_submission='Alpha original',
            subject='Company rename case',
            scenario='Problem',
            requester_priority='normal',
        )
        middle = Company.objects.create(name="Middle company")
        other = Ticket.objects.create(
            requester=customer,
            created_by=customer,
            company=middle,
            entity=middle.entities.get(is_parent=True),
            company_name_at_submission='Middle company',
            subject='Other case',
            scenario='Problem',
            requester_priority='normal',
        )
        self.client.force_login(admin)
        response = self.client.post(
            reverse('admin:accounts_company_change', args=[company.pk]),
            {
                'name': 'Zulu renamed',
                '_save': 'Save',
                'entities-TOTAL_FORMS': '0',
                'entities-INITIAL_FORMS': '0',
                'entities-MIN_NUM_FORMS': '0',
                'entities-MAX_NUM_FORMS': '1000',
            },
        )
        self.assertEqual(response.status_code, 302)
        response = self.client.get(reverse('home'))
        self.assertContains(response, '<td class="case-company" data-label="Group">Zulu renamed</td>', html=True)
        response = self.client.get(reverse('home'), {'q': 'Zulu renamed'})
        self.assertEqual([row.pk for row in response.context['page_obj']], [ticket.pk])
        response = self.client.get(reverse('home'), {'sort': 'company'})
        self.assertEqual([row.pk for row in response.context['page_obj']], [other.pk, ticket.pk])
        response = self.client.get(reverse('ticket_detail', args=[ticket.pk]))
        self.assertContains(response, '<dt>Group</dt><dd>Zulu renamed</dd>', html=True)
        ticket.refresh_from_db()
        self.assertEqual(ticket.company_name_at_submission, 'Alpha original')
        customer.company = other.company
        customer.save(update_fields=['company'])
        from django.db.models import ProtectedError

        with self.assertRaises(ProtectedError):
            company.delete()

    def test_direct_creation_snapshots_to_without_overwriting_explicit_contacts(self):
        customer = User.objects.create_user('snapshot-owner', email='original@example.com')
        contacts = [
            {'additional_emails': ['copy@example.com'], 'phone': '11111'},
            {'email': '', 'additional_emails': ['copy@example.com']},
            {'email': 'case@example.com', 'additional_emails': ['copy@example.com']},
        ]
        group = Company.objects.create(name="Contact group")
        tickets = [
            Ticket.objects.create(
                company=group,
                entity=group.entities.get(is_parent=True),
                requester=customer,
                created_by=customer,
                subject='Saved recipients',
                scenario='Problem',
                requester_priority='normal',
                contact_details=details,
            )
            for details in contacts
        ]
        customer.email = 'changed@example.com'
        customer.save(update_fields=['email'])
        for ticket, original, expected in zip(tickets, contacts, ['original@example.com', '', 'case@example.com']):
            ticket.refresh_from_db()
            self.assertEqual(ticket.contact_email, expected)
            self.assertEqual(ticket.contact_details, {**original, 'email': expected})
            ticket.subject = 'Updated subject'
            ticket.save(update_fields=['subject'])
            ticket.refresh_from_db()
            self.assertEqual(ticket.contact_email, expected)

    def test_profile_changes_show_current_owner_without_changing_case_contacts(self):
        customer = User.objects.create_user(
            'profile-owner',
            first_name='Original',
            last_name='Owner',
            email='account@example.com',
            phone='11111',
            position='Original role',
            department='Original department',
            must_change_password=False,
            company=Company.objects.create(name='Profile customer'),
        )
        ticket = create_ticket(
            customer,
            customer,
            'Profile contact case',
            Component.objects.filter(active=True).first(),
            'Problem',
            '',
            '',
            None,
            'normal',
            requester_name='Case contact',
            email='case@example.com',
            additional_emails=['copy@example.com'],
            phone='22222',
            position='Case role',
            department='Case department',
        )
        original_contacts = deepcopy(ticket.contact_details)
        self.client.force_login(customer)
        data = {field: getattr(customer, field) for field in ProfileForm.Meta.fields}
        data.update(
            username=customer.username,
            first_name='Updated',
            last_name='Person',
            phone='33333',
            position='Updated role',
            department='Updated department',
        )
        response = self.client.post(reverse('profile_settings'), data)
        self.assertRedirects(response, reverse('profile_settings'))

        response = self.client.get(reverse('ticket_detail', args=[ticket.pk]))
        for detail in [
            '<summary>Account owner / current profile</summary>',
            '<dt>Username</dt><dd>profile-owner</dd>',
            '<dt>Name</dt><dd>Updated Person</dd>',
            '<dt>Primary account email</dt><dd><a href="mailto:account@example.com">account@example.com</a></dd>',
            '<dt>Contact number</dt><dd><a href="tel:33333">33333</a></dd>',
            '<dt>Position</dt><dd>Updated role</dd>',
            '<dt>Department</dt><dd>Updated department</dd>',
            '<summary>Case contact details</summary>',
            '<dt>Notification To</dt><dd><a href="mailto:case@example.com">case@example.com</a></dd>',
            '<dt>Notification Cc</dt><dd><a href="mailto:copy@example.com">copy@example.com</a></dd>',
        ]:
            self.assertContains(response, detail, html=True)
        ticket.refresh_from_db()
        self.assertEqual(ticket.requester_id, customer.pk)
        self.assertEqual(ticket.requester_name_at_submission, 'Case contact')
        self.assertEqual(ticket.contact_details, original_contacts)
        self.assertEqual(ticket.notification_emails, ['case@example.com', 'copy@example.com'])
        customer.refresh_from_db()
        self.assertEqual(customer.email, 'account@example.com')
