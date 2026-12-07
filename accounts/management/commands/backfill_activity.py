from django.core.management.base import BaseCommand

from accounts.audit import record_existing_event
from tickets.models import ConfigurationEvent, ExportEvent, Message, TicketEvent


class Command(BaseCommand):
    help = 'Import existing case, reply, configuration and export history into the activity log without duplicates.'

    def handle(self, **options):
        total = 0
        for model in (TicketEvent, ConfigurationEvent, ExportEvent, Message):
            related = 'author' if model is Message else 'actor'
            for event in model.objects.select_related(related).iterator(chunk_size=1000):
                record_existing_event(event)
                total += 1
        self.stdout.write(self.style.SUCCESS(f'Checked {total} historical events; missing activity records imported.'))
