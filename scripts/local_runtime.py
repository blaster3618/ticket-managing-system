"""Supervise the portal, workers and weekly encrypted backups."""

import argparse
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Thread
import time

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from config.runtime_guard import single_instance, AlreadyRunning
from config.production_paths import native_pilot, storage_layout
from scripts import weekly_backup
from scripts.runtime_logs import RuntimeLog, SupervisorLogHandler, drain_output, prune_old_logs

log = logging.getLogger('local-runtime')


def restart_delay(failures):
    return min(60, 5 * 2 ** min(max(failures - 1, 0), 4))


def next_backup_due():
    try:
        return weekly_backup.due_at(PROJECT)
    except (OSError, ValueError) as error:
        log.error('Backup history is unavailable (%s); retry in one hour.', type(error).__name__)
        return datetime.now(timezone.utc) + timedelta(hours=1)


class Child:
    def __init__(self, name, command, project, logs):
        self.name, self.command, self.project = name, command, project
        self.log_path = logs / f'{name}.log'
        self.output = RuntimeLog(self.log_path, log.warning)
        self.reader = None
        self.process = None
        self.next_start = 0
        self.started_at = 0
        self.failures = 0

    def start(self, now):
        self.output.write(f'\n[{datetime.now(timezone.utc).isoformat()}] Starting {self.name}\n'.encode())
        command = (
            [sys.executable, '-u', str(PROJECT / 'scripts/runtime_child.py'), *self.command]
            if os.name == 'nt'
            else self.command
        )
        self.process = subprocess.Popen(
            command,
            cwd=self.project,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            start_new_session=os.name != 'nt',
            creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0),
        )
        # A dedicated reader works with anonymous pipes on both Windows and POSIX.
        reader = Thread(
            target=drain_output, args=(self.process.stdout, self.output), name=f'{self.name}-log', daemon=True
        )
        try:
            reader.start()
        except RuntimeError:
            self.process.stdout.close()
            self.stop()
            raise
        self.reader = reader
        self.started_at = now
        log.info('%s started (PID %s). Log: %s', self.name, self.process.pid, self.log_path)

    def tick(self, now):
        if self.process is not None and self.process.poll() is not None:
            code = self.process.returncode
            self.stop()
            self.failures = (0 if now - self.started_at >= 300 else self.failures) + 1
            self.next_start = now + restart_delay(self.failures)
            log.error('%s exited with code %s; restarting in %ss', self.name, code, restart_delay(self.failures))
        if self.process is None and now >= self.next_start:
            try:
                self.start(now)
            except OSError as error:
                self.failures += 1
                self.next_start = now + restart_delay(self.failures)
                log.error(
                    '%s could not start (%s); retrying in %ss',
                    self.name,
                    type(error).__name__,
                    restart_delay(self.failures),
                )

    def stop(self):
        if self.process is None:
            return
        if os.name != 'nt':
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(timeout=10)
            except ProcessLookupError:
                pass
            except subprocess.TimeoutExpired:
                pass
            finally:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.process.wait(timeout=10)
        if self.process.poll() is None:
            try:
                self.process.send_signal(getattr(signal, 'CTRL_BREAK_EVENT', signal.SIGTERM))
                self.process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
                self.process.wait(timeout=10)
        if self.reader is not None:
            # Reap descendants first so their inherited write handles are closed.
            self.reader.join(timeout=5)
            if self.reader.is_alive():
                log.warning('%s log drain timed out. Some output may be missing.', self.name)
            self.reader = None
        log.info('%s stopped (exit %s)', self.name, self.process.returncode)
        self.process = None


def private_address(value):
    address = IPv4Address(value)
    first, second = address.packed[:2]
    if not (first == 10 or (first == 172 and 16 <= second <= 31) or (first, second) == (192, 168)):
        raise ValueError('Select a private LAN IPv4 address.')
    return address


def web_command(port, production=False, lan=False):
    command = [sys.executable, '-u', '-m', 'waitress']
    if production:
        return command + [
            f'--listen=127.0.0.1:{port}',
            '--trusted-proxy=127.0.0.1',
            '--trusted-proxy-count=1',
            '--trusted-proxy-headers=x-forwarded-proto x-forwarded-for x-forwarded-host',
            'config.wsgi:application',
        ]
    if isinstance(lan, IPv4Address):
        command.append(f'--listen={lan}:{port}')
    address = '0.0.0.0' if lan is True else '127.0.0.1'
    return command + [f'--listen={address}:{port}', 'config.pilot_wsgi:application']


def production_ready(manage, logs, running):
    # The database service may start later than the portal after a reboot.
    for command in (['check', '--deploy'], ['migrate', '--check', '--noinput']):
        check = Child('preflight', manage + command, PROJECT, logs)
        failures = 0
        while running():
            check.start(time.monotonic())
            try:
                while (code := check.process.poll()) is None and time.monotonic() - check.started_at < 60:
                    if not running():
                        return False
                    time.sleep(1)
            finally:
                check.stop()
            if code == 0:
                break
            failures += 1
            delay = restart_delay(failures)
            log.error(
                'Startup %s failed or timed out (exit %s). Check configuration, PostgreSQL '
                'and pending migrations. See %s. Retrying in %ss.',
                ' '.join(command),
                code,
                check.log_path,
                delay,
            )
            for _ in range(delay):
                if not running():
                    return False
                time.sleep(1)
        else:
            return False
    return running()


def supervise(args, logs):
    if os.name == 'nt':
        from scripts.windows_processes import OwnedProcesses

        owner = OwnedProcesses(args.parent_pid)
    else:
        owner = None  # Docker owns the process tree; SIGTERM runs the cleanup below.

    def parent_alive():
        return owner.parent_alive() if owner else os.getppid() == args.parent_pid

    manage = [sys.executable, '-u', str(PROJECT / 'manage.py')]
    production = getattr(args, 'production', False)
    stop_request = args.runtime / 'stop.request' if production else None

    def stopping():
        return production and (getattr(args, 'terminating', False) or stop_request.exists())

    if production and not production_ready(manage, logs, lambda: parent_alive() and not stopping()):
        log.info('Launcher closed or stop requested during startup.')
        return
    workers = (
        [Child('mail', manage + ['process_mail', '--interval', '30'], PROJECT, logs)]
        if args.mail_worker
        else [
            Child('web', web_command(args.port, production, getattr(args, 'lan', False)), PROJECT, logs),
            Child('mail', manage + ['process_mail', '--interval', '30'], PROJECT, logs),
        ]
    )
    backup = Child(
        'backup',
        [sys.executable, '-u', str(PROJECT / 'scripts/weekly_backup.py'), '--runtime', str(args.runtime)],
        PROJECT,
        logs,
    )
    next_backup = next_backup_due() if not args.mail_worker else None
    next_log_cleanup = 0
    if next_backup:
        log.info('Next backup due: %s (runs now if overdue)', next_backup.isoformat())
    try:
        while parent_alive():
            if stopping():
                log.info('Stop requested. Waiting for any running backup to finish.')
                break
            now = time.monotonic()
            for worker in workers:
                worker.tick(now)
            if now >= next_log_cleanup:
                next_log_cleanup = now + 86400
                try:
                    prune_old_logs(logs)
                except (OSError, RuntimeError) as error:
                    log.warning('Log cleanup unavailable (%s). Will retry tomorrow.', type(error).__name__)
            if backup.process is not None:
                code = backup.process.poll()
                if code is not None or now - backup.started_at > 1800:
                    backup.stop()
                    if code == 0:
                        next_backup = next_backup_due()
                        log.info('Backup completed; next due %s', next_backup.isoformat())
                    else:
                        next_backup = datetime.now(timezone.utc) + timedelta(hours=1)
                        log.error(
                            'Backup failed or timed out (exit %s); retry at %s. Previous successful copies retained.',
                            code,
                            next_backup.isoformat(),
                        )
                    try:
                        with single_instance('weekly-backup:' + weekly_backup.database_key()):
                            weekly_backup.cleanup_incomplete(PROJECT)
                    except AlreadyRunning:
                        log.info('Another backup owns temporary-file cleanup.')
                    except (OSError, ValueError) as error:
                        log.error(
                            'Backup temporary-file cleanup failed (%s); retained for the next attempt.',
                            type(error).__name__,
                        )
            elif next_backup and datetime.now(timezone.utc) >= next_backup:
                try:
                    backup.start(now)
                except OSError as error:
                    log.error('Backup could not start (%s); retry in one hour.', type(error).__name__)
                    next_backup = datetime.now(timezone.utc) + timedelta(hours=1)
            time.sleep(1)
        else:
            log.info('Launcher closed; stopping owned processes.')
    except KeyboardInterrupt:
        log.info('Stop requested; stopping owned processes.')
    finally:
        for child in reversed(workers):
            child.stop()
        if stopping() and backup.process is not None:
            while parent_alive() and backup.process.poll() is None and time.monotonic() - backup.started_at < 1800:
                time.sleep(1)
        backup.stop()
        # Only the web supervisor owns backups; standalone mail mode leaves them alone.
        if not args.mail_worker:
            try:
                with single_instance('weekly-backup:' + weekly_backup.database_key()):
                    weekly_backup.cleanup_incomplete(PROJECT)
            except AlreadyRunning:
                pass
            except (OSError, ValueError) as error:
                log.error(
                    'Backup temporary-file cleanup failed (%s); retained for the next attempt.', type(error).__name__
                )


def parse_options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--parent-pid', type=int, required=True)
    parser.add_argument('--mail-worker', action='store_true')
    parser.add_argument('--with-mail', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--lan', nargs='?', const=True, default=False, type=private_address, metavar='PRIVATE_IPV4')
    parser.add_argument('--production', action='store_true', help='Run behind a trusted local HTTPS proxy.')
    args = parser.parse_args(argv)
    args.logs = PROJECT / '.local/logs'
    if args.production:
        if args.lan or args.mail_worker:
            parser.error('--production cannot be combined with --lan or --mail-worker.')
        if not 1 <= args.port <= 65535:
            parser.error('Set a valid production port (1-65535).')
        if (
            os.environ.get('DJANGO_SETTINGS_MODULE') != 'config.production'
            or os.environ.get('DJANGO_TRUST_PROXY_SSL') != '1'
            or not os.environ.get('PORTAL_STATE_DIR')
        ):
            parser.error('Production requires config.production, DJANGO_TRUST_PROXY_SSL=1 and PORTAL_STATE_DIR.')
    if args.production or native_pilot():
        try:
            storage = storage_layout(PROJECT)
        except ValueError as error:
            parser.error(str(error))
        args.logs = storage.logs
        if args.production:
            if not args.runtime.is_absolute() or args.runtime.resolve() != storage.state:
                parser.error('--runtime must match the absolute PORTAL_STATE_DIR.')
            args.runtime = storage.state
    return args


def main(argv=None):
    args = parse_options(argv)
    os.environ['PORTAL_RUNTIME'] = str(args.runtime.resolve())
    if os.name != 'nt':

        def stop(signum, frame):
            if args.production:
                # systemd stops the supervisor first. Allow an encrypted backup to finish.
                args.terminating = True
                return
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, stop)
    logs = args.logs / (datetime.now(timezone.utc).strftime('%Y-%m-%d_%H%M%SZ') + '-' + str(os.getpid()))
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(message)s',
        handlers=[SupervisorLogHandler(logs / 'supervisor.log'), logging.StreamHandler(sys.stdout)],
    )
    key = 'supervisor:' + ('mail:' if args.mail_worker else 'web:') + weekly_backup.database_key()
    try:
        with single_instance(key):
            log.info(
                'Production runtime starting. Logs: %s'
                if args.production
                else 'Runtime starting. Press Ctrl+C to stop. Logs: %s',
                logs,
            )
            supervise(args, logs)
    except AlreadyRunning:
        log.error('Another launcher for this database and mode is already running.')
        return 3
    except Exception as error:
        log.error('Supervisor failed (%s)', type(error).__name__)
        import traceback

        traceback.print_tb(error.__traceback__)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
