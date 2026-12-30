import os
from contextlib import ExitStack
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from config.runtime_guard import AlreadyRunning, single_instance
from scripts.local_runtime import Child, restart_delay, supervise, next_backup_due


class RuntimeTests(unittest.TestCase):
    def test_installed_lan_keeps_loopback_and_binds_only_the_selected_address(self):
        from scripts.local_runtime import private_address, web_command

        self.assertEqual(web_command(8080)[-2], '--listen=127.0.0.1:8080')
        self.assertEqual(web_command(8080, lan=True)[-2], '--listen=0.0.0.0:8080')
        for ip in ('192.168.1.50', '172.31.0.5', '10.1.2.3'):
            command = web_command(8080, lan=private_address(ip))
            self.assertEqual(command[4:-1], [f'--listen={ip}:8080', '--listen=127.0.0.1:8080'])
        for ip in ('0.0.0.0', '127.0.0.1', '172.32.0.1', '8.8.8.8', '192.168.1.50:80', '::1'):
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                private_address(ip)

    def test_windows_proxy_adapter_contract(self):
        from deploy import production
        from deploy.windows import production as windows
        from scripts.local_runtime import web_command

        for name in ('main', 'configure', 'validate_mail', 'cli'):
            self.assertIs(getattr(windows, name), getattr(production, name))

        # Installed YARP adapters check the whole command before substituting their guarded listener.
        self.assertEqual(
            web_command(8080, production=True, lan=False),
            [
                sys.executable,
                '-u',
                '-m',
                'waitress',
                '--listen=127.0.0.1:8080',
                '--trusted-proxy=127.0.0.1',
                '--trusted-proxy-count=1',
                '--trusted-proxy-headers=x-forwarded-proto x-forwarded-for x-forwarded-host',
                'config.wsgi:application',
            ],
        )

    @unittest.skipIf(os.name == 'nt', 'POSIX native launcher')
    def test_native_lan_access_requires_an_explicit_host(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            launcher = root / 'launchers/start-local.sh'
            launcher.parent.mkdir()
            launcher.write_bytes((Path(__file__).resolve().parents[2] / 'launchers' / launcher.name).read_bytes())
            (root / '.local').mkdir()
            (root / '.local/dev-env.sh').touch()
            python = root / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/sh\necho "$DJANGO_ALLOWED_HOSTS $*"\n')
            python.chmod(0o700)
            for host in ('', '192.168.1.20', '*'):
                with self.subTest(host=host):
                    run = subprocess.run(
                        ['sh', str(launcher)],
                        env=dict(os.environ, PORTAL_LAN_HOST=host),
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    if host == '*':
                        self.assertNotEqual(run.returncode, 0)
                        self.assertNotIn('local_runtime.py', run.stdout)
                        continue
                    self.assertEqual(run.returncode, 0, run.stderr)
                    command = run.stdout.splitlines()[-1]
                    hosts = 'localhost,127.0.0.1' + (',' + host if host else '')
                    self.assertIn(hosts + ' -u scripts/local_runtime.py', command)
                    self.assertEqual('--lan' in command.split(), bool(host))

    def test_every_launch_mode_runs_one_combined_worker_at_thirty_seconds(self):
        for standalone, combined in ((True, False), (False, True), (False, False)):
            with (
                self.subTest(standalone=standalone, combined=combined),
                tempfile.TemporaryDirectory() as folder,
                ExitStack() as stack,
            ):
                args = SimpleNamespace(
                    parent_pid=0, runtime=Path(folder), mail_worker=standalone, with_mail=combined, port=8080
                )
                if os.name == 'nt':
                    owner = stack.enter_context(patch('scripts.windows_processes.OwnedProcesses'))
                    owner.return_value.parent_alive.return_value = False
                stack.enter_context(patch('scripts.local_runtime.os.getppid', return_value=1))
                children = stack.enter_context(patch('scripts.local_runtime.Child'))
                stack.enter_context(patch('scripts.local_runtime.next_backup_due', return_value=None))
                stack.enter_context(patch('scripts.local_runtime.weekly_backup.cleanup_incomplete'))
                supervise(args, Path(folder))
                commands = [call.args[1] for call in children.call_args_list if 'process_mail' in call.args[1]]
                self.assertEqual(len(commands), 1)
                self.assertEqual(commands[0][commands[0].index('--interval') + 1], '30')
                self.assertNotIn('--deadlines-only', commands[0])

    def test_only_web_supervisor_cleans_backup_files_on_shutdown(self):
        for mail_worker in (False, True):
            with self.subTest(mail_worker=mail_worker), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                args = SimpleNamespace(parent_pid=0, runtime=Path(folder), mail_worker=mail_worker, port=8080)
                if os.name == 'nt':
                    owner = stack.enter_context(patch('scripts.windows_processes.OwnedProcesses'))
                    owner.return_value.parent_alive.return_value = False
                stack.enter_context(patch('scripts.local_runtime.Child'))
                stack.enter_context(patch('scripts.local_runtime.next_backup_due', return_value=None))
                cleanup = stack.enter_context(patch('scripts.local_runtime.weekly_backup.cleanup_incomplete'))
                supervise(args, Path(folder))
                if mail_worker:
                    cleanup.assert_not_called()
                else:
                    cleanup.assert_called_once()

    def test_supervisor_retries_log_cleanup_daily_without_interrupting_workers(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            args = SimpleNamespace(parent_pid=1, runtime=Path(folder), mail_worker=True)
            if os.name == 'nt':
                owner = stack.enter_context(patch('scripts.windows_processes.OwnedProcesses'))
                owner.return_value.parent_alive.side_effect = [True, True, True, False]
            else:
                stack.enter_context(patch('scripts.local_runtime.os.getppid', side_effect=[1, 1, 1, 2]))
            mail, backup = Mock(), Mock(process=None)
            stack.enter_context(patch('scripts.local_runtime.Child', side_effect=[mail, backup]))
            clock = stack.enter_context(patch('scripts.local_runtime.time'))
            clock.monotonic.side_effect = [10, 100, 86410]
            cleanup = stack.enter_context(patch('scripts.local_runtime.prune_old_logs', side_effect=[OSError, None]))
            with self.assertLogs('local-runtime', level='WARNING'):
                supervise(args, Path(folder))
            self.assertEqual(cleanup.call_count, 2)
            self.assertEqual(mail.tick.call_count, 3)

    @unittest.skipUnless(os.name == 'nt', 'Windows supervisor')
    def test_combined_mail_runs_once_with_web_and_stops_with_launcher(self):
        for enabled in (False, True):
            with self.subTest(with_mail=enabled), tempfile.TemporaryDirectory() as folder:
                args = SimpleNamespace(
                    parent_pid=os.getpid(), runtime=Path(folder), mail_worker=False, with_mail=enabled, port=8080
                )
                children = []

                def child(name, command, project, logs):
                    result = Mock(name=name)
                    result.process = None
                    children.append((name, command, result))
                    return result

                with (
                    patch('scripts.windows_processes.OwnedProcesses') as owner,
                    patch('scripts.local_runtime.Child', side_effect=child),
                    patch('scripts.local_runtime.next_backup_due', return_value=None),
                    patch('scripts.local_runtime.weekly_backup.cleanup_incomplete'),
                    patch('scripts.local_runtime.time.sleep'),
                ):
                    owner.return_value.parent_alive.side_effect = [True, False]
                    supervise(args, Path(folder))
                self.assertEqual([row[0] for row in children], ['web', 'mail', 'backup'])
                self.assertNotIn('--deadlines-only', children[1][1])
                self.assertEqual(
                    children[0][1][2:], ['-m', 'waitress', '--listen=127.0.0.1:8080', 'config.pilot_wsgi:application']
                )
                for _, _, process in children:
                    process.stop.assert_called_once()
                children[0][2].tick.assert_called_once()
                children[1][2].tick.assert_called_once()

    @unittest.skipIf(os.name == 'nt', 'POSIX process groups')
    def test_posix_worker_has_owned_group_and_stops(self):
        with tempfile.TemporaryDirectory() as folder:
            child = Child('worker', [sys.executable, '-c', 'import time; time.sleep(120)'], Path(folder), Path(folder))
            child.start(0)
            process = child.process
            try:
                self.assertEqual(os.getpgid(process.pid), process.pid)
            finally:
                child.stop()
            self.assertIsNotNone(process.poll())
            self.assertIsNone(child.process)

    def test_lock_rejects_duplicate_and_releases_after_exception(self):
        key = 'test-runtime-' + str(os.getpid())
        with self.assertRaises(ValueError):
            with single_instance(key):
                with self.assertRaises(AlreadyRunning):
                    with single_instance(key):
                        self.fail('Duplicate entered')
                raise ValueError('stop')
        with single_instance(key):
            pass

    def test_restart_delay_is_bounded(self):
        self.assertEqual([restart_delay(i) for i in (1, 2, 3, 50)], [5, 10, 20, 60])

    def test_unavailable_backup_history_defers_backup_without_stopping_runtime(self):
        from datetime import datetime, timezone

        before = datetime.now(timezone.utc)
        with (
            patch('scripts.local_runtime.weekly_backup.due_at', side_effect=OSError('disk unavailable')),
            self.assertLogs('local-runtime', level='ERROR'),
        ):
            due = next_backup_due()
        self.assertGreaterEqual((due - before).total_seconds(), 3600)
        self.assertLess((due - before).total_seconds(), 3605)

    def test_failed_child_restarts_and_retains_both_outputs(self):
        with tempfile.TemporaryDirectory() as folder:
            child = Child(
                'worker',
                [sys.executable, '-u', '-c', "print('failure evidence'); raise SystemExit(7)"],
                Path(folder),
                Path(folder),
            )
            child.tick(0)
            child.process.wait(timeout=10)
            child.tick(1)
            self.assertIsNone(child.process)
            self.assertEqual(child.next_start, 6)
            child.tick(5)
            self.assertIsNone(child.process)
            child.tick(6)
            child.process.wait(timeout=10)
            child.stop()
            self.assertEqual(child.log_path.read_text().count('failure evidence'), 2)

    @unittest.skipUnless(os.name == 'nt', 'Windows supervisor')
    def test_failed_backup_is_not_retried_in_a_tight_loop_and_children_stop(self):
        from datetime import datetime, timezone

        with tempfile.TemporaryDirectory() as folder:
            args = SimpleNamespace(parent_pid=os.getpid(), runtime=Path(folder), mail_worker=False, port=8000)
            web, worker, backup = Mock(), Mock(), Mock()
            backup.process = None

            def started(now):
                backup.process = Mock()
                backup.process.poll.return_value = 1
                backup.started_at = now

            backup.start.side_effect = started
            backup.stop.side_effect = lambda: setattr(backup, 'process', None)
            with (
                patch('scripts.windows_processes.OwnedProcesses') as owner,
                patch('scripts.local_runtime.Child', side_effect=[web, worker, backup]),
                patch(
                    'scripts.local_runtime.weekly_backup.due_at', return_value=datetime(2020, 1, 1, tzinfo=timezone.utc)
                ),
                patch('scripts.local_runtime.weekly_backup.cleanup_incomplete'),
                patch('scripts.local_runtime.time.sleep'),
                self.assertLogs('local-runtime', level='ERROR') as logs,
            ):
                owner.return_value.parent_alive.side_effect = [True, True, True, False]
                supervise(args, Path(folder))
            backup.start.assert_called_once()
            web.stop.assert_called_once()
            worker.stop.assert_called_once()
            self.assertIn('retry at', '\n'.join(logs.output))

    @unittest.skipUnless(os.name == 'nt', 'Windows process ownership')
    def test_failed_worker_wrapper_does_not_leave_its_actual_command_alive(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ready = root / 'actual.pid'
            command = [
                sys.executable,
                '-u',
                '-c',
                (
                    'import os, sys, time; from pathlib import Path; '
                    'Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(120)'
                ),
                str(ready),
            ]
            child = Child('worker', command, root, root)
            child.tick(0)
            handle = None
            try:
                deadline = time.monotonic() + 10
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(ready.exists())
                from scripts.windows_processes import process_handle, is_running, close_handle

                handle = process_handle(int(ready.read_text()))
                child.process.kill()
                child.process.wait(timeout=10)
                child.tick(1)
                deadline = time.monotonic() + 2
                while is_running(handle) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(is_running(handle), 'An actual worker survived its failed launcher wrapper')
            finally:
                child.stop()
                if handle:
                    # Cleanup the deliberately orphaned command when running against the old code.
                    from scripts.windows_processes import kernel
                    from ctypes import wintypes

                    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
                    kill_handle = kernel.OpenProcess(1, False, int(ready.read_text()))
                    if kill_handle:
                        kernel.TerminateProcess(kill_handle, 1)
                        close_handle(kill_handle)
                    close_handle(handle)

    @unittest.skipUnless(os.name == 'nt', 'Windows process ownership')
    def test_supervisor_death_kills_its_process_tree_and_releases_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            ready = Path(folder) / 'child.pid'
            code = '''
import os, subprocess, sys, time
from pathlib import Path
from scripts.windows_processes import OwnedProcesses
from config.runtime_guard import single_instance
with single_instance(sys.argv[2]):
    job = OwnedProcesses(os.getppid())
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])
    Path(sys.argv[1]).write_text(str(child.pid))
    time.sleep(120)
'''
            key = 'test-process-tree-' + str(os.getpid())
            process = subprocess.Popen([sys.executable, '-c', code, str(ready), key])
            try:
                deadline = time.monotonic() + 10
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(ready.exists(), 'Supervisor could not establish process ownership')
                from scripts.windows_processes import process_handle, is_running, close_handle

                child_handle = process_handle(int(ready.read_text()))
                try:
                    self.assertTrue(is_running(child_handle))
                    process.kill()
                    process.wait(timeout=10)
                    deadline = time.monotonic() + 5
                    while is_running(child_handle) and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertFalse(is_running(child_handle), 'Child survived supervisor crash')
                    with single_instance(key):
                        pass
                finally:
                    close_handle(child_handle)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
