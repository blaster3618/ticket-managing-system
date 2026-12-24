import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from config.production_paths import storage_paths
from scripts import weekly_backup


class ProductionStorageTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.state = self.root / 'private state'
        self.release = self.root / 'release'
        self.release.mkdir()
        (self.state / 'attachments').mkdir(parents=True)
        for filename in ('age', 'recipient', 'pg_dump.exe' if os.name == 'nt' else 'pg_dump'):
            (self.root / filename).touch()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    'DJANGO_SETTINGS_MODULE': 'config.production',
                    'DJANGO_ALLOWED_HOSTS': 'support.example.com',
                    'DJANGO_SECRET_KEY': 'isolated-test-only-' * 4,
                    'PORTAL_STATE_DIR': str(self.state),
                    'PORTAL_PG_BIN': str(self.root),
                    'PORTAL_BACKUP_AGE': str(self.root / 'age'),
                    'PORTAL_BACKUP_RECIPIENTS': str(self.root / 'recipient'),
                },
            )
        )
        os.environ.pop('PRIVATE_ATTACHMENT_ROOT', None)

    def test_django_and_backup_share_private_paths_across_releases(self):
        for files in (self.state / 'attachments', self.root / 'custom uploads'):
            if files != self.state / 'attachments':
                files.mkdir()
                os.environ['PRIVATE_ATTACHMENT_ROOT'] = str(files)
            args = weekly_backup.configuration(self.release, self.root)
            self.assertEqual(args.files, files)
            self.assertEqual(args.mail_settings, self.state / 'mail-settings.json')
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
assert settings.STATIC_ROOT == Path(sys.argv[2]).parent / 'staticfiles'
''',
                    str(args.files),
                    str(args.mail_settings),
                ],
                check=True,
            )
        backup = weekly_backup.backup_directory(self.release)
        self.assertEqual(backup.parent, self.state / 'backups/weekly')
        self.assertEqual(backup, weekly_backup.backup_directory(self.root / 'next release'))

    def test_rejects_unsafe_locations(self):
        for key, paths in (
            ('PORTAL_STATE_DIR', [self.release, self.release / 'config', self.root, 'relative']),
            (
                'PRIVATE_ATTACHMENT_ROOT',
                [
                    self.release / 'uploads',
                    self.state,
                    'relative',
                    self.state / 'staticfiles/uploads',
                    self.state / 'backups',
                ],
            ),
        ):
            for path in paths:
                with self.subTest(key=key, path=path), patch.dict(os.environ, {key: str(path)}):
                    with self.assertRaises(ValueError):
                        weekly_backup.backup_directory(self.release)

    def test_cleanup_only_removes_incomplete_folders_for_this_database(self):
        root = weekly_backup.backup_directory(self.release)
        incomplete = root / 'portal-backup-partial'
        incomplete.mkdir(parents=True)
        protected = [root / 'manual', root.parent / 'another-db/portal-backup-partial']
        for folder in protected:
            folder.mkdir(parents=True)
        weekly_backup.cleanup_incomplete(self.release)
        self.assertFalse(incomplete.exists())
        self.assertTrue(all(path.is_dir() for path in protected))

    def test_cleanup_refuses_a_redirected_backup_tree(self):
        root = weekly_backup.backup_directory(self.release)
        resolve = Path.resolve
        # Simulate a junction without requiring Windows link-creation privileges.
        with patch.object(Path, 'resolve', lambda path: self.state / 'staticfiles' if path == root else resolve(path)):
            with self.assertRaisesRegex(ValueError, 'Managed backups'):
                weekly_backup.cleanup_incomplete(self.release)

    def test_pilot_ignores_production_state(self):
        os.environ['DJANGO_SETTINGS_MODULE'] = 'config.pilot'
        self.assertEqual(storage_paths(self.release), (self.release / '.local', self.release / 'private-attachments'))


if __name__ == '__main__':
    unittest.main()
