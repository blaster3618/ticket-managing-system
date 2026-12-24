import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, call, patch

from scripts import local_runtime as runtime


class ProductionRuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name).resolve()
        self.argv = ['--production', '--runtime', str(self.state), '--parent-pid', str(os.getpid())]
        env = patch.dict(
            os.environ,
            DJANGO_SETTINGS_MODULE='config.production',
            DJANGO_TRUST_PROXY_SSL='1',
            PORTAL_STATE_DIR=str(self.state),
            PRIVATE_ATTACHMENT_ROOT='',
            PGDATABASE='runtime_test_only',
        )
        env.start()
        self.addCleanup(env.stop)

    def test_production_requires_matching_state_private_listener_and_trusted_proxy(self):
        args = runtime.parse_options(self.argv + ['--port', '18211'])
        self.assertEqual(args.runtime, self.state)
        command = runtime.web_command(args.port, args.production)
        self.assertIn('--listen=127.0.0.1:18211', command)
        self.assertIn('--trusted-proxy=127.0.0.1', command)
        self.assertEqual(command[-1], 'config.wsgi:application')
        for extra, env in [
            (['--lan'], {}),
            (['--mail-worker'], {}),
            (['--port', '0'], {}),
            ([], {'DJANGO_SETTINGS_MODULE': 'config.pilot'}),
            ([], {'DJANGO_TRUST_PROXY_SSL': '0'}),
            ([], {'PORTAL_STATE_DIR': ''}),
            ([], {'PORTAL_STATE_DIR': str(runtime.PROJECT)}),
            ([], {'PORTAL_STATE_DIR': str(self.state / 'other')}),
        ]:
            with (
                self.subTest(extra=extra, env=env),
                patch.dict(os.environ, env),
                patch('sys.stderr'),
                self.assertRaises(SystemExit) as error,
            ):
                runtime.parse_options(self.argv + extra)
            self.assertEqual(error.exception.code, 2)

    def test_preflight_retries_failed_database_check_without_applying_migrations(self):
        checks, database = Mock(), Mock()
        checks.process.poll.return_value = 0
        database.process.poll.side_effect = [1, 1, 0]
        with (
            patch.object(runtime, 'Child', side_effect=[checks, database]) as child,
            patch.object(time, 'sleep') as sleep,
            self.assertLogs(runtime.log, level='ERROR'),
        ):
            self.assertTrue(runtime.production_ready(['manage.py'], self.state, lambda: True))
        self.assertEqual(
            [c.args[1] for c in child.call_args_list],
            [['manage.py', 'check', '--deploy'], ['manage.py', 'migrate', '--check', '--noinput']],
        )
        self.assertEqual(database.start.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(1)] * (5 + 10))

    def test_preflight_can_stop_during_a_check_or_retry_delay(self):
        for result in (None, 1):
            with (
                self.subTest(result=result),
                patch.object(runtime, 'Child') as child,
                patch.object(time, 'sleep'),
                patch.object(runtime.log, 'error'),
            ):
                check = child.return_value
                check.process.poll.return_value = result
                check.started_at = time.monotonic()
                running = Mock(side_effect=[True, True, False])
                self.assertFalse(runtime.production_ready(['manage.py'], self.state, running))
                check.stop.assert_called_once()
                check.start.assert_called_once()

    def test_existing_stop_marker_prevents_any_launch_and_keeps_logs_external(self):
        marker = self.state / 'stop.request'
        marker.touch()
        result = subprocess.run(
            [sys.executable, '-B', 'scripts/local_runtime.py', *self.argv],
            cwd=runtime.PROJECT,
            timeout=15,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(marker.exists())
        self.assertEqual([p.name for p in self.state.rglob('*.log')], ['supervisor.log'])

    def test_stop_marker_drains_running_backup_and_stops_other_workers(self):
        self.check_drain(signal_stop=False)

    def test_systemd_shutdown_drains_backup_without_leaving_stop_marker(self):
        self.check_drain(signal_stop=True)
        self.assertFalse((self.state / 'stop.request').exists())

    def check_drain(self, signal_stop):
        from contextlib import ExitStack

        with ExitStack() as stack:
            if os.name == 'nt':
                owner = stack.enter_context(patch('scripts.windows_processes.OwnedProcesses'))
                owner.return_value.parent_alive.return_value = True
            else:
                stack.enter_context(patch.object(os, 'getppid', return_value=os.getpid()))
            web, mail, backup = Mock(), Mock(), Mock()
            backup.process.poll.side_effect = [None, None, 0]
            backup.started_at = time.monotonic()
            stack.enter_context(patch.object(runtime, 'production_ready', return_value=True))
            stack.enter_context(patch.object(runtime, 'Child', side_effect=[web, mail, backup]))
            stack.enter_context(patch.object(runtime, 'next_backup_due', return_value=None))
            stack.enter_context(patch.object(runtime.weekly_backup, 'cleanup_incomplete'))
            args = runtime.parse_options(self.argv)

            def request_stop(_):
                if signal_stop:
                    args.terminating = True
                else:
                    (self.state / 'stop.request').touch()

            sleep = stack.enter_context(patch.object(time, 'sleep', side_effect=request_stop))
            runtime.supervise(args, self.state)
            for worker in (web, mail):
                worker.tick.assert_called_once()
                worker.stop.assert_called_once()
            self.assertEqual(sleep.call_count, 2)
            self.assertEqual(backup.process.poll.call_count, 3)
            backup.stop.assert_called_once()
