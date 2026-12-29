import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from config.production_paths import storage_layout, storage_paths
from scripts import local_runtime, weekly_backup


class NativeStorageTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.root = Path(folder).resolve()
        self.app = self.root / 'portal'
        self.app.mkdir()
        self.state = self.root / 'company data'
        for name in ('Database', 'Attachments', 'Configuration', 'Recovery', 'Logs', 'Backups'):
            (self.state / name).mkdir(parents=True)
        self.enterContext(
            patch.dict(
                os.environ,
                DJANGO_SETTINGS_MODULE='config.pilot',
                DJANGO_SECRET_KEY='isolated-test-only',
                PORTAL_NATIVE_STATE_DIR=str(self.state),
                PORTAL_STATE_DIR='ignored-by-pilot',
            )
        )
        for key in ('PRIVATE_ATTACHMENT_ROOT', 'PORTAL_BACKUP_AGE', 'PORTAL_BACKUP_RECIPIENTS', 'PORTAL_PG_BIN'):
            os.environ.pop(key, None)

    def test_backup_and_django_share_data_across_releases_but_tools_stay_with_runtime(self):
        age = self.app / '.local/tools/age/age/age.exe'
        pg = self.app / '.local/pgsql/bin'
        recipient = self.state / 'Recovery/backup-recipient.txt'
        for path in (age, pg / ('pg_dump.exe' if os.name == 'nt' else 'pg_dump'), recipient):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        args = weekly_backup.configuration(self.app, self.app)
        self.assertEqual(args.age, age)
        self.assertEqual(args.pg_bin, pg)
        self.assertEqual(args.files, self.state / 'Attachments')
        self.assertEqual(args.mail_settings, self.state / 'Configuration/mail-settings.json')
        self.assertEqual(args.recipients, recipient)
        backup = weekly_backup.backup_directory(self.app)
        self.assertEqual(backup.parent, self.state / 'Backups/weekly')
        self.assertEqual(backup, weekly_backup.backup_directory(self.root / 'next release'))
        subprocess.run(
            [
                sys.executable,
                '-B',
                '-c',
                '''
import sys
from pathlib import Path
from django.conf import settings
assert settings.PRIVATE_ATTACHMENT_ROOT == Path(sys.argv[1])
assert settings.MAIL_CONFIGURATION_FILE == Path(sys.argv[2])
''',
                str(args.files),
                str(args.mail_settings),
            ],
            check=True,
        )
        alternate = self.root / 'other-recipient.txt'
        alternate.touch()
        os.environ['PORTAL_BACKUP_RECIPIENTS'] = str(alternate)
        os.environ['PRIVATE_ATTACHMENT_ROOT'] = str(args.files)
        self.assertEqual(weekly_backup.configuration(self.app, self.app).recipients, alternate)

    def test_supervisor_and_workers_share_external_logs_and_keep_runtime(self):
        with (
            patch.object(local_runtime, 'PROJECT', self.app),
            patch.object(local_runtime, 'supervise') as supervise,
            patch.object(local_runtime, 'single_instance'),
            patch.object(local_runtime, 'SupervisorLogHandler') as handler,
            patch.object(local_runtime.logging, 'basicConfig'),
            patch.object(local_runtime.signal, 'signal'),
        ):
            self.assertEqual(local_runtime.main(['--runtime', str(self.app), '--parent-pid', '123']), 0)
        args, logs = supervise.call_args.args
        self.assertEqual(args.runtime, self.app)
        self.assertEqual(logs.parent, self.state / 'Logs')
        handler.assert_called_once_with(logs / 'supervisor.log')

    def test_other_settings_ignore_native_state(self):
        os.environ.pop('PORTAL_STATE_DIR')
        for module in ('config.settings', 'config.production'):
            with self.subTest(module=module), patch.dict(os.environ, DJANGO_SETTINGS_MODULE=module):
                self.assertEqual(storage_paths(self.app), (self.app / '.local', self.app / 'private-attachments'))

    def test_rejects_unsafe_roots_and_conflicting_uploads(self):
        invalid = ('', 'relative', self.app, self.app / 'data', self.root, self.root / 'missing')
        for path in (*invalid, self.app / '../company data'):
            with self.subTest(path=path), patch.dict(os.environ, PORTAL_NATIVE_STATE_DIR=str(path)):
                with self.assertRaises(ValueError):
                    storage_layout(self.app)
        with patch.dict(os.environ, PRIVATE_ATTACHMENT_ROOT=str(self.state / 'Logs')):
            with self.assertRaisesRegex(ValueError, 'PRIVATE_ATTACHMENT_ROOT'):
                storage_layout(self.app)

    def test_no_fallback_when_a_directory_is_missing_or_redirected(self):
        resolve = Path.resolve
        for path in (self.state, *self.state.iterdir(), self.state / 'Configuration/mail-settings.json'):
            with (
                self.subTest(path=path),
                patch.object(Path, 'resolve', lambda p: self.root / 'elsewhere' if p == path else resolve(p)),
                self.assertRaises(ValueError),
            ):
                storage_layout(self.app)
        (self.state / 'Database').rmdir()
        with self.assertRaisesRegex(ValueError, 'Database'):
            weekly_backup.backup_directory(self.app)
