"""Replace local demo cases, preserving accounts and configuration."""
from datetime import timedelta
from unittest.mock import patch
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from accounts.models import User
from accounts.permissions import is_support
from tickets.models import Attachment, Category, Component, Message, Ticket, TicketEvent
from tickets import workflow


class Command(BaseCommand):
    help = "Replace all local cases with ten examples using existing users. Back up the database and private files first."

    def add_arguments(self, parser):
        parser.add_argument('--confirm-reset', action='store_true')

    @transaction.atomic
    def handle(self, **options):
        if not settings.DEBUG or not options['confirm_reset']:
            raise CommandError('Requires DEBUG and --confirm-reset. Back up local cases first.')
        users = list(User.objects.filter(is_active=True).select_related('company').order_by('pk'))
        customers = [u for u in users if not is_support(u) and u.company_id and u.get_full_name().strip()]
        staff = [u for u in users if is_support(u) and not u.is_superuser] or [u for u in users if is_support(u)]
        categories = list(Category.objects.filter(active=True))
        modules = list(Component.objects.filter(active=True))
        if not customers or not staff or not categories or not modules:
            raise CommandError('Keep an active customer with name/company, support user, category and functional module before resetting.')
        # Only case records are reset; private bytes remain available in the backup.
        Attachment.objects.all().delete()
        Message.objects.all().delete()
        TicketEvent.objects.all().delete()
        Ticket.objects.update(duplicate_of=None)
        Ticket.objects.all().delete()
        now = timezone.now()

        def at(minutes, action, *args, **kwargs):
            moment = now - timedelta(minutes=minutes)
            with patch('django.utils.timezone.now', return_value=moment):
                result = action(*args, **kwargs)
            ticket_id = result.pk if isinstance(result, Ticket) else result.ticket_id
            # Field default callables retain their original clock; align new events with the demo action.
            TicketEvent.objects.filter(ticket_id=ticket_id, created_at__gt=moment).update(created_at=moment)
            return result

        examples = [
            ('Sales order cannot be added', 'Sales', 'Technical', 'high', 90, 'new', 'Adding a sales order returns an account determination error.', 'The sales order should be saved.'),
            ('Stock quantity differs between warehouses', 'Inventory', 'General', 'normal', 35, 'new', 'The warehouse summary differs from the inventory posting list.', 'Both reports should show the same available stock.'),
            ('Approval workflow stops at purchasing manager', 'Purchasing', 'Technical', 'urgent', 180, 'reply', 'A purchase order remains pending after the manager approves it.', 'The approved order should be released.'),
            ('Invoice PDF is missing the company logo', 'Financials', 'Technical', 'normal', 240, 'responded', 'The logo is missing when an invoice is exported as PDF.', 'The approved layout should include the company logo.'),
            ('Bank reconciliation has unmatched transactions', 'Banking', 'General', 'high', 300, 'waiting', 'Three imported bank transactions cannot be matched.', 'Transactions should match the corresponding payments.'),
            ('Delivery document cannot be printed', 'Sales', 'Technical', 'normal', 360, 'vendor', 'Printing a delivery document fails on the warehouse printer.', 'The delivery note should print using the assigned layout.'),
            ('Exchange rate update did not run', 'Administration', 'Technical', 'normal', 1440, 'resolved', 'The scheduled exchange rate update did not run overnight.', 'Daily rates should load before posting begins.'),
            ('New user cannot access sales reports', 'Reports', 'Account', 'low', 2880, 'closed', 'A new colleague cannot open the sales analysis report.', 'The colleague should have access to the approved reports.'),
            ('Customer payment is assigned to the wrong invoice', 'Banking', 'Billing', 'high', 200, 'handover', 'An incoming payment was linked to a different open invoice.', 'The payment should settle the correct customer invoice.'),
            ('Inventory valuation report export is blank', 'Reports', 'Technical', 'high', 300, 'reopened', 'Exporting the inventory valuation report produces a blank spreadsheet.', 'The exported file should contain the displayed report rows.'),
        ]
        for i, (subject, module_hint, category_hint, priority, age, mode, scenario, expected) in enumerate(examples):
            customer, owner = customers[i % len(customers)], staff[i % len(staff)]
            module = next((m for m in modules if m.name.startswith(module_hint) and (module_hint != 'Sales' or 'A/R' in m.name)), modules[0])
            category = next((c for c in categories if c.name.startswith(category_hint)), categories[0])
            ticket = at(age, workflow.create_ticket, customer, customer, subject, module, scenario, expected, scenario, None, priority, category=category)
            if mode == 'new': continue
            ticket = at(age-5, workflow.claim_ticket, owner, ticket.pk)
            if mode == 'handover':
                at(age-10, workflow.add_message, owner, ticket.pk, 'Checked the payment allocation. A finance specialist will finish the correction.', 'internal')
                ticket.refresh_from_db()
                colleague = staff[(i+1) % len(staff)]
                if colleague.pk != owner.pk: at(age-20, workflow.reassign_ticket, owner, ticket.pk, ticket.version, colleague, 'Please review the allocation and confirm the correction with the customer.')
                continue
            at(age-20, workflow.add_message, owner, ticket.pk, 'We have reviewed the request and are checking the configuration.', 'public')
            ticket.refresh_from_db()
            if mode == 'reply':
                at(15, workflow.add_message, customer, ticket.pk, 'The issue still happens for purchase order 24018. Please check the approval stage again.', 'public')
                at(5, workflow.add_message, owner, ticket.pk, 'Reproduced in the test company; reviewing the approval template.', 'internal')
            elif mode == 'waiting':
                at(45, workflow.transition_ticket, owner, ticket.pk, ticket.version, 'waiting_requester', 'Please provide the bank statement date and the three transaction references.')
            elif mode == 'vendor':
                at(60, workflow.transition_ticket, owner, ticket.pk, ticket.version, 'waiting_third_party', 'Printer vendor is checking the driver and spooler logs.')
            elif mode in {'resolved', 'closed', 'reopened'}:
                ticket = at(120 if mode != 'resolved' else 60, workflow.transition_ticket, owner, ticket.pk, ticket.version, 'resolved', 'The configuration has been corrected and verified. Please confirm the result.')
                if mode == 'closed': at(90, workflow.transition_ticket, customer, ticket.pk, ticket.version, 'closed', 'Confirmed: the report opens correctly. Thank you.')
                if mode == 'reopened': at(10, workflow.transition_ticket, customer, ticket.pk, ticket.version, 'reopen', 'The export works for one warehouse, but is still blank when all warehouses are selected.')
        self.stdout.write(self.style.SUCCESS(f'Created {len(examples)} example cases using {len(customers)} existing customers and {len(staff)} existing staff. Accounts and settings preserved.'))
