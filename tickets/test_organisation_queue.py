from django.test import TestCase
from django.core.exceptions import ValidationError
from accounts.models import Company, User
from .test_workflow import WorkflowFixture
from . import workflow


class OrganisationQueueTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()

    def test_first_public_reply_claims_without_replacing_an_owner(self):
        workflow.add_message(self.customer, self.ticket.pk, 'More information', 'public')
        workflow.add_message(self.staff_b, self.ticket.pk, 'Investigating', 'internal')
        with self.assertRaises(ValidationError):
            workflow.add_message(self.staff_a, self.ticket.pk, '', 'public')
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.owner_id)
        workflow.add_message(self.staff_a, self.ticket.pk, 'Please send logs', 'public')
        workflow.add_message(self.staff_b, self.ticket.pk, 'I can help too', 'public')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.owner_id, self.staff_a.pk)
        self.assertEqual(self.ticket.events.filter(kind='claimed').count(), 1)
        self.assertEqual(self.ticket.events.get(kind='claimed').visibility, 'internal')

    def test_first_reply_can_claim_and_propose_solution(self):
        workflow.add_message(self.staff_a, self.ticket.pk, 'Apply this fix', 'public', next_status='solution_given')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.owner_id, self.staff_a.pk)
        self.assertEqual(self.ticket.status, 'solution_given')

    def test_admin_solution_action_also_claims(self):
        self.staff_a.is_superuser = True
        self.staff_a.save()
        workflow.transition_ticket(self.staff_a, self.ticket.pk, self.ticket.version, 'solution_given', 'Apply this fix')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.owner_id, self.staff_a.pk)
        self.assertEqual(self.ticket.status, 'solution_given')

    def test_organisation_rows_are_read_only_and_do_not_search_private_content(self):
        colleague = User.objects.create_user('colleague', company=self.company, must_change_password=False)
        workflow.add_message(self.staff_a, self.ticket.pk, 'PrivateConversationMarker', 'public')
        self.client.force_login(colleague)
        response = self.client.get('/')
        self.assertContains(response, self.ticket.subject)
        self.assertEqual(response.context['metrics']['waiting'], 0)
        self.assertNotContains(response, f'href="/tickets/{self.ticket.pk}/"')
        self.assertNotContains(response, self.ticket.scenario)
        for query in ['PrivateConversationMarker', self.ticket.scenario]:
            self.assertNotContains(self.client.get('/', {'q': query}), self.ticket.subject)
        self.assertContains(self.client.get('/', {'q': self.ticket.subject}), self.ticket.subject)
        self.assertEqual(self.client.get(f'/tickets/{self.ticket.pk}/').status_code, 404)
        self.assertEqual(self.client.post(f'/tickets/{self.ticket.pk}/messages/', {'body':'Change', 'visibility':'public'}).status_code, 404)
        self.assertEqual(self.client.post(f'/tickets/{self.ticket.pk}/attachments/').status_code, 404)
        self.assertEqual(self.client.post(f'/tickets/{self.ticket.pk}/details/').status_code, 404)
        self.client.force_login(self.customer)
        self.assertContains(self.client.get('/'), f'href="/tickets/{self.ticket.pk}/"')
        other_company = Company.objects.create(name='Another organisation')
        for company in [other_company, None]:
            colleague.company = company
            colleague.save()
            self.client.force_login(colleague)
            self.assertNotContains(self.client.get('/'), self.ticket.subject)
