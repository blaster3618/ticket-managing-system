import time
import json
import logging
from contextlib import nullcontext
from datetime import timedelta
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, close_old_connections
from django.utils import timezone
from mail_integration.inbound import poll_inboxes
from mail_integration.models import InboundMail, MailWorkerState
from mail_integration.services import process_outbox
from mail_integration.sent_sync import process_sent_sync
from config.maintenance import shared_access, MaintenanceBusy
from config.runtime_guard import single_instance, AlreadyRunning
from accounts.software_updates import start_daily_checks

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Process deadlines and optional email. The recurring full worker also runs daily cleanup.'

    def add_arguments(self, parser):
        parser.add_argument('--interval', type=int, default=0)
        parser.add_argument(
            '--deadlines-only', action='store_true', help='Close expired cases without reading or sending email.'
        )

    def handle(self, *args, **options):
        interval = options['interval']
        if interval and interval < 10:
            raise CommandError('Use an interval of at least 10 seconds.')
        key = json.dumps(
            [
                'worker',
                'deadlines' if options['deadlines_only'] else 'mail',
                *[str(connection.settings_dict.get(k, '')) for k in ('HOST', 'PORT', 'NAME')],
            ]
        )
        try:
            with single_instance(key) if interval else nullcontext():
                self.run_cycles(interval, options['deadlines_only'])
        except AlreadyRunning as error:
            raise CommandError(str(error), returncode=3) from error

    def _heartbeat(self, *, started_at=None, error=''):
        now = timezone.now()
        defaults = {'checked_at': now, 'last_error': error}
        if started_at is not None:
            defaults['started_at'] = started_at
        try:
            # Startup and error heartbeats also run outside the normal cycle lock.
            # The backup verifies all tables, including worker state, before and after dumping.
            with shared_access(connection):
                MailWorkerState.objects.update_or_create(pk=1, defaults=defaults)
        except MaintenanceBusy:
            return
        except DatabaseError:
            # A database outage must reach the worker retry loop, not replace it
            # with a second failing heartbeat write.
            logger.warning('Mail worker heartbeat unavailable', exc_info=False)

    def _daily_cleanup(self):
        # The cycle already holds both the single-worker and backup coordination locks.
        for command in ('clearsessions', 'cleanup_attachments'):
            try:
                call_command(command, stdout=self.stdout, stderr=self.stderr)
            except Exception as error:
                # Never expose paths or connection details, or let a bad upload stall mail.
                logger.error('Daily %s failed (%s). Will retry tomorrow.', command, type(error).__name__)

    def run_cycles(self, interval, deadlines_only):
        started_at = timezone.now()
        next_cleanup = 0
        if not deadlines_only:
            self._heartbeat(started_at=started_at)
            if interval:
                start_daily_checks()
        try:
            while True:
                close_old_connections()
                try:
                    with connection.cursor() as cursor:
                        # One worker owns each complete mail/deadline cycle.
                        cursor.execute('SELECT pg_try_advisory_lock(742031)')
                        locked = cursor.fetchone()[0]
                    if locked:
                        try:
                            with shared_access(connection):
                                from tickets import workflow

                                if interval and not deadlines_only and time.monotonic() >= next_cleanup:
                                    self._daily_cleanup()
                                    next_cleanup = time.monotonic() + 86400
                                workflow.queue_solution_reminders()
                                closed = workflow.close_expired_solutions()
                                self.stdout.write(f'{timezone.now().isoformat()} Closed {closed} expired solutions.')
                                if not deadlines_only:
                                    received = poll_inboxes()
                                    sent = process_outbox()
                                    synced = process_sent_sync()
                                    # Keep deduplication records; dispose of processed message sources after 30 days.
                                    InboundMail.objects.filter(
                                        created_at__lt=timezone.now() - timedelta(days=30),
                                        status__in=['accepted', 'ignored', 'rejected'],
                                    ).update(raw=b'', body='')
                                    self.stdout.write(
                                        (
                                            f'{timezone.now().isoformat()} Processed {received} incoming messages; '
                                            f'sent {sent} emails; synced {synced} Sent messages.'
                                        )
                                    )
                                if not deadlines_only:
                                    self._heartbeat(started_at=started_at)
                        finally:
                            with connection.cursor() as cursor:
                                cursor.execute('SELECT pg_advisory_unlock(742031)')
                except MaintenanceBusy:
                    if not interval:
                        raise CommandError('Backup in progress; run this command again shortly.')
                    self.stdout.write('Backup in progress; worker will retry after its interval.')
                except Exception as error:
                    if not deadlines_only:
                        self._heartbeat(started_at=started_at, error=type(error).__name__)
                    if not interval:
                        raise
                    kind = 'database error' if isinstance(error, DatabaseError) else 'error'
                    self.stderr.write(
                        (
                            f'{timezone.now().isoformat()} Worker {kind} ({type(error).__name__}); '
                            f'retrying in {interval} seconds.'
                        )
                    )
                    # Keep stack locations without logging exception text that may contain credentials.
                    safe_error = RuntimeError(type(error).__name__)
                    logger.error('Worker cycle failed', exc_info=(RuntimeError, safe_error, error.__traceback__))
                    connection.close()
                if not interval:
                    break
                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write('Worker stopped.')
