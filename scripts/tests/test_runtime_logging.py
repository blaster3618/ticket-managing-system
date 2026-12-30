import errno
import logging
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.local_runtime import Child
from scripts.runtime_logs import RuntimeLog, SupervisorLogHandler, prune_old_logs


class LogRetentionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'logs'
        self.current = self.run_folder('2000-01-01_000000Z-1')

    def run_folder(self, name, files=('supervisor.log',)):
        folder = self.root / name
        folder.mkdir(parents=True)
        for file in files:
            path = folder / file
            path.write_bytes(b'old')
            os.utime(path, (1, 1))
        os.utime(folder, (1, 1))
        return folder

    def test_only_removes_old_inactive_recognized_runs(self):
        stale = self.run_folder('2000-01-02_000000Z-2', ('web.log.3', 'mail.log', 'backup.log', 'preflight.log'))
        self.run_folder('2000-01-03_000000Z-3')  # Still running
        self.run_folder('2000-01-04_000000Z-4', ('web.log', 'operator-notes'))
        self.run_folder('2000-02-31_000000Z-5')
        self.run_folder('2999-01-01_000000Z-6')
        self.run_folder('other')
        recent = self.run_folder('2000-01-05_000000Z-7')
        os.utime(recent / 'supervisor.log')
        (self.root / 'postgres.log').touch()
        expected = set(self.root.iterdir()) - {stale}
        with patch('scripts.runtime_logs._supervisor_alive', side_effect=lambda pid: pid == 3):
            prune_old_logs(self.current)
        self.assertEqual(set(self.root.iterdir()), expected)

    def test_preserves_linked_runs_and_files(self):
        external = self.root.parent / 'outside'
        external.mkdir()
        target = external / 'mail.log'
        target.write_bytes(b'outside')
        folder = self.run_folder('2000-01-03_000000Z-3')
        link = self.root / '2000-01-04_000000Z-4'
        try:
            link.symlink_to(external, target_is_directory=True)
            (folder / 'web.log').symlink_to(target)
        except OSError:
            self.skipTest('Creating symlinks requires additional permissions on this host.')
        for path in (external, target, folder):
            os.utime(path, (1, 1))
        with patch('scripts.runtime_logs._supervisor_alive', return_value=False):
            prune_old_logs(self.current)
        self.assertTrue(link.is_symlink())
        self.assertTrue((folder / 'web.log').is_symlink())
        self.assertTrue((folder / 'supervisor.log').exists())
        self.assertEqual(target.read_bytes(), b'outside')

    def test_one_locked_run_does_not_prevent_other_cleanup(self):
        locked = self.run_folder('2000-01-02_000000Z-2')
        stale = self.run_folder('2000-01-03_000000Z-3')
        unlink = Path.unlink

        def remove(path):
            if path.parent == locked:
                raise PermissionError('locked file')
            unlink(path)

        with (
            patch('scripts.runtime_logs._supervisor_alive', return_value=False),
            patch.object(Path, 'unlink', remove),
            self.assertLogs('local-runtime', level='WARNING'),
        ):
            prune_old_logs(self.current)
        self.assertTrue(locked.exists())
        self.assertFalse(stale.exists())


class RuntimeLoggingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.logs = self.root / 'logs'

    def start_worker(self, source):
        child = Child('mail', [sys.executable, '-u', '-c', source], self.root, self.logs)
        self.addCleanup(child.stop)
        child.start(0)
        return child

    def test_exit_drains_both_streams_before_restart(self):
        self.logs.mkdir()
        child = self.start_worker(
            """
import sys
sys.stdout.buffer.write(b'begin\\n')
sys.stderr.buffer.write(b'x' * 131072)
sys.stdout.buffer.write(b'final bytes without a newline')
raise SystemExit(7)
"""
        )
        self.assertEqual(child.process.wait(timeout=30), 7)
        with self.assertLogs('local-runtime', level='ERROR'):
            child.tick(1)
        self.assertIsNone(child.process)
        self.assertEqual(child.next_start, 6)
        suffix = b'begin\n' + b'x' * 131072 + b'final bytes without a newline'
        self.assertTrue(child.log_path.read_bytes().endswith(suffix))

    def test_rotation_keeps_only_the_latest_four_files_in_order(self):
        self.logs.mkdir()
        child = self.start_worker(
            """
import sys
for letter in b'ABCDE':
    sys.stdout.buffer.write(bytes([letter]) * 1048576)
sys.stderr.buffer.write(b'finished')
"""
        )
        self.assertEqual(child.process.wait(timeout=30), 0)
        child.stop()
        files = [self.logs / name for name in ('mail.log.3', 'mail.log.2', 'mail.log.1', 'mail.log')]
        self.assertCountEqual(self.logs.glob('mail.log*'), files)
        for path in files:
            self.assertLessEqual(path.stat().st_size, 1024 * 1024)
            self.assertGreater(path.stat().st_size, 0)
        retained = b''.join(path.read_bytes() for path in files)
        output = b''.join(bytes([letter]) * (1024 * 1024) for letter in b'ABCDE') + b'finished'
        self.assertTrue(output.endswith(retained))

    def test_worker_drains_past_log_errors_and_recovers_without_restarting(self):
        # A regular file blocks log creation even if tests run as root.
        self.logs.touch()
        child = self.start_worker(
            """
from pathlib import Path
import sys
# Write more than a pipe can buffer while the log is unavailable.
for stream in (sys.stdout, sys.stderr):
    stream.buffer.write(b'x' * 1048576)
Path('logs').unlink()
Path('logs').mkdir(exist_ok=True)
sys.stderr.buffer.write(b'logging resumed')
"""
        )
        self.assertEqual(child.process.wait(timeout=30), 0)
        child.stop()
        self.assertTrue(child.log_path.read_bytes().endswith(b'logging resumed'))


class LogStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / 'mail.log'
        self.warnings = []
        self.output = RuntimeLog(self.path, self.warnings.append)

    def test_full_disk_and_failed_diagnostics_do_not_interrupt_output(self):
        # Fail the write itself after a successful open. The real database is never used.
        with patch.object(self.output, 'report', side_effect=OSError('diagnostic disk full')) as report:
            with patch.object(Path, 'open') as opened:
                stream = opened.return_value.__enter__.return_value
                with open(self.path, 'wb') as handle:
                    stream.fileno.return_value = handle.fileno()
                    stream.write.side_effect = OSError(errno.ENOSPC, 'full')
                    self.output.write(b'first')
                    self.output.write(b'second')
                    self.assertEqual(stream.write.call_count, 2)
                    report.assert_called_once()
            self.output.write(b'recovered')
            self.assertEqual(report.call_count, 2)
        self.assertEqual(self.path.read_bytes(), b'recovered')

    def test_rotation_denied_is_retried_and_does_not_append_to_a_full_file(self):
        with patch('scripts.runtime_logs.MAX_BYTES', 8):
            self.output.write(b'12345678')
            with patch.object(Path, 'replace', side_effect=PermissionError(errno.EACCES, 'denied')):
                self.output.write(b'discarded')
                self.output.write(b'discarded')
            self.assertEqual(self.path.read_bytes(), b'12345678')
            self.assertEqual(len(self.warnings), 1)
            self.output.write(b'after')
        self.assertEqual(self.path.read_bytes(), b'after')
        self.assertEqual((self.root / 'mail.log.1').read_bytes(), b'12345678')
        self.assertEqual(len(self.warnings), 2)
        self.assertIn('resumed', self.warnings[1])

    def test_locked_active_file_does_not_shift_archives_again_on_each_retry(self):
        replace = Path.replace

        def locked(path, destination):
            if path == self.path:
                raise PermissionError(errno.EACCES, 'file in use')
            return replace(path, destination)

        with patch('scripts.runtime_logs.MAX_BYTES', 1):
            self.output.write(b'1234')
            with patch.object(Path, 'replace', locked):
                self.output.write(b'x')
                self.output.write(b'y')
            self.output.write(b'5')
        archived = [self.root / f'mail.log.{i}' for i in (3, 2, 1)]
        self.assertEqual(b''.join(p.read_bytes() for p in archived + [self.path]), b'2345')

    def test_supervisor_starts_even_when_log_directory_is_blocked(self):
        (self.root / 'logs').touch()
        (self.root / 'stop.request').touch()
        result = subprocess.run(
            [
                sys.executable,
                '-B',
                'scripts/local_runtime.py',
                '--production',
                '--runtime',
                str(self.root),
                '--parent-pid',
                str(os.getpid()),
            ],
            cwd=Path(__file__).resolve().parents[2],
            env=dict(
                os.environ,
                DJANGO_SETTINGS_MODULE='config.production',
                DJANGO_TRUST_PROXY_SSL='1',
                PORTAL_STATE_DIR=str(self.root),
                PRIVATE_ATTACHMENT_ROOT='',
                PGDATABASE='log_test_only',
            ),
            timeout=15,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('supervisor.log unavailable', result.stderr)
        self.assertIn('stop requested', result.stdout.lower())

    def test_supervisor_preserves_utf8_bytes_and_rotates_by_byte_count(self):
        handler = SupervisorLogHandler(self.root / 'supervisor.log')
        self.addCleanup(handler.close)
        with patch('scripts.runtime_logs.MAX_BYTES', 5):
            for message in ('✓', 'é'):
                handler.handle(logging.LogRecord('test', logging.INFO, '', 0, message, (), None))
        files = [self.root / 'supervisor.log.1', self.root / 'supervisor.log']
        self.assertEqual([p.stat().st_size for p in files], [5, 2])
        self.assertEqual(b''.join(p.read_bytes() for p in files), '✓\né\n'.encode())
