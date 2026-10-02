import time
from datetime import timedelta
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, close_old_connections
from django.utils import timezone
from mail_integration.inbound import poll_inbox
from mail_integration.models import InboundMail
from mail_integration.services import process_outbox


class Command(BaseCommand):
    help = 'Process email once, or repeat with --interval SECONDS. No mail is sent when disabled.'

    def add_arguments(self, parser):
        parser.add_argument('--interval', type=int, default=0)

    def handle(self, *args, **options):
        interval = options['interval']
        if interval and interval < 10: raise CommandError('Use an interval of at least 10 seconds.')
        if not settings.PORTAL_MAIL_ENABLED:
            self.stdout.write('Email is disabled. Configure it before starting the worker.')
            return
        try:
            while True:
                close_old_connections()
                with connection.cursor() as cursor:
                    # ponytail: one mailbox worker; split locks only if multiple mailboxes are added.
                    cursor.execute('SELECT pg_try_advisory_lock(742031)')
                    locked = cursor.fetchone()[0]
                if locked:
                    try:
                        received = poll_inbox()
                        sent = process_outbox()
                        # Keep deduplication records; dispose of processed message sources after 30 days.
                        InboundMail.objects.filter(created_at__lt=timezone.now()-timedelta(days=30), status__in=['accepted','ignored','rejected']).update(raw=b'', body='')
                        self.stdout.write(f'Processed {received} incoming messages; sent {sent} emails. See Settings > Email for delivery and inbox errors.')
                    finally:
                        with connection.cursor() as cursor: cursor.execute('SELECT pg_advisory_unlock(742031)')
                if not interval: break
                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write('Email worker stopped.')
