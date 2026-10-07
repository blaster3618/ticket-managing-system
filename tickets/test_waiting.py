from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from .test_workflow import WorkflowFixture
from . import workflow
from .forms import TransitionForm, MessageForm
from .models import Ticket


class WaitingTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()

    def test_waiting_group_filters_all_three_states_for_both_roles(self):
        customer_case = workflow.create_ticket(self.customer, self.customer, 'Customer wait', self.component, 'Details', '', '', None, 'normal')
        third_case = workflow.create_ticket(self.customer, self.customer, 'Vendor wait', self.component, 'Details', '', '', None, 'normal')
        workflow.transition_ticket(self.staff_a, customer_case.pk, customer_case.version, 'pending_customer', 'Please reply')
        workflow.transition_ticket(self.staff_a, third_case.pk, third_case.version, 'waiting_third_party', 'Vendor investigating')
        for actor in [self.customer, self.staff_a]:
            self.client.force_login(actor)
            response = self.client.get('/?queue=waiting')
            self.assertEqual({t.pk for t in response.context['page_obj']}, {self.ticket.pk, customer_case.pk, third_case.pk})
            self.assertContains(response, 'role="group" aria-label="Waiting"')
            self.assertContains(response, '<details class="waiting-navigation"')
            self.assertContains(response, 'Show or hide waiting statuses')
            self.assertContains(response, 'aria-label="Pending for third party"')
            self.assertNotContains(response, 'data-queue="waiting"')
            group = next(i for i in response.context['navigation_items'] if i['value'] == 'waiting')
            self.assertEqual([i['value'] for i in group['children']], ['needs_response', 'pending_customer', 'waiting_third_party'])
            for queue, expected in [('needs_response',self.ticket), ('pending_customer',customer_case), ('waiting_third_party',third_case)]:
                result = self.client.get('/?queue='+queue)
                self.assertEqual([t.pk for t in result.context['page_obj']], [expected.pk])
            # Customer "Needs your reply" remains specific to Pending Customer.
            self.assertEqual(response.context['metrics']['waiting'], 1)
        workflow.archive_ticket(self.staff_a, third_case.pk, Ticket.objects.get(pk=third_case.pk).version)
        self.assertEqual(self.client.get('/?queue=waiting').context['page_obj'].paginator.count, 2)

    def test_reply_defaults_to_keep_current_status(self):
        self.client.force_login(self.staff_a)
        response = self.client.get(f'/tickets/{self.ticket.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['reply_form']['next_status'].value(), 'keep')
        self.assertEqual(MessageForm()['next_status'].value(), 'keep')

    def test_third_party_status_transitions_permissions_and_response_clock(self):
        with self.assertRaises(PermissionDenied):
            workflow.transition_ticket(self.customer, self.ticket.pk, self.ticket.version, 'waiting_third_party', 'Wait')
        ticket = workflow.transition_ticket(self.staff_a, self.ticket.pk, self.ticket.version, 'waiting_third_party', 'Awaiting vendor')
        self.assertEqual(ticket.status, 'waiting_third_party')
        self.assertIsNone(ticket.unanswered_since)
        self.assertIsNone(ticket.solution_expires_at)
        self.assertIn('waiting_third_party', dict(MessageForm().fields['next_status'].choices))
        self.assertIn('pending_support', dict(TransitionForm(ticket=ticket, support=True).fields['target_status'].choices))
        workflow.add_message(self.staff_a, ticket.pk, 'Private investigation', 'internal')
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'waiting_third_party')
        ticket = workflow.transition_ticket(self.staff_a, ticket.pk, ticket.version, 'pending_support', 'Vendor responded')
        self.assertIsNotNone(ticket.unanswered_since)
        workflow.add_message(self.staff_a, ticket.pk, 'Waiting again', 'public', next_status='waiting_third_party')
        workflow.add_message(self.customer, ticket.pk, 'More information', 'public')
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'pending_support')
        ticket = workflow.transition_ticket(self.staff_a, ticket.pk, ticket.version, 'solution_given', 'Fixed')
        with self.assertRaises(ValidationError):
            workflow.transition_ticket(self.staff_a, ticket.pk, ticket.version, 'waiting_third_party', 'Wait')
