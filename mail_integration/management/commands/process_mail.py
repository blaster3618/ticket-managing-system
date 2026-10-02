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
    help = 'Process case deadlines and optional email, once or with --interval SECONDS.'

    def add_arguments(self, parser):
        parser.add_argument('--interval', type=int, default=0)

    def handle(self, *args, **options):
        interval = options['interval']
        if interval and interval < 10: raise CommandError('Use an interval of at least 10 seconds.')
        try:
            while True:
                close_old_connections()
                with connection.cursor() as cursor:
                    # ponytail: one mailbox worker; split locks only if multiple mailboxes are added.
                    cursor.execute('SELECT pg_try_advisory_lock(742031)')
                    locked = cursor.fetchone()[0]
                if locked:
                    try:
                        from tickets.workflow import close_expired_solutions
                        closed = close_expired_solutions()
                        received = poll_inbox()
                        sent = process_outbox()
                        # Keep deduplication records; dispose of processed message sources after 30 days.
                        InboundMail.objects.filter(created_at__lt=timezone.now()-timedelta(days=30), status__in=['accepted','ignored','rejected']).update(raw=b'', body='')
                        self.stdout.write(f'Closed {closed} expired solutions; processed {received} incoming messages; sent {sent} emails.')
                    finally:
                        with connection.cursor() as cursor: cursor.execute('SELECT pg_advisory_unlock(742031)')
                if not interval: break
                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write('Email worker stopped.')
