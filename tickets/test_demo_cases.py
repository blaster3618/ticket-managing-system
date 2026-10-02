import io
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from accounts.models import User
from .models import Ticket, Component, Category
from .test_workflow import WorkflowFixture


class DemoCasesTests(WorkflowFixture, TestCase):
    def setUp(self): self.make_fixture()

    def test_reset_is_explicit_and_preserves_users_and_configuration(self):
        users = list(User.objects.order_by('pk').values())
        modules, categories = Component.objects.count(), Category.objects.count()
        with override_settings(DEBUG=False), self.assertRaises(CommandError):
            call_command('reset_demo_cases', confirm_reset=True, stdout=io.StringIO())
        self.assertEqual(Ticket.objects.count(), 1)
        with override_settings(DEBUG=True):
            with self.assertRaises(CommandError):call_command('reset_demo_cases', stdout=io.StringIO())
            call_command('reset_demo_cases', confirm_reset=True, stdout=io.StringIO())
        self.assertEqual(list(User.objects.order_by('pk').values()), users)
        self.assertEqual((Component.objects.count(), Category.objects.count()), (modules, categories))
        self.assertEqual(Ticket.objects.count(), 10)
        self.assertEqual(Ticket.objects.filter(status='pending_support', owner=None).count(), 2)
        self.assertEqual(Ticket.objects.filter(status='pending_support',unanswered_since__isnull=False).count(),7)
        self.assertEqual(Ticket.objects.filter(status__in=['solution_given','closed']).count(),2)
        for ticket in Ticket.objects.all():
            for event in ticket.events.all():self.assertLessEqual(event.created_at,ticket.internal_updated_at)
