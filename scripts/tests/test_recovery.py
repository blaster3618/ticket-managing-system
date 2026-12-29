import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import recovery


class MailSettingsBackupTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.files = self.root / 'files'
        self.files.mkdir()
        (self.files / ('a' * 32)).write_bytes(b'attachment')
        self.config = self.root / 'mail-settings.json'
        self.config.write_text('{"MAIL_SMTP_PASSWORD": "test-only"}', encoding='utf-8')
        self.archive = self.root / 'backup.age'
        self.args = SimpleNamespace(
            files=self.files,
            output=self.archive,
            pg_bin=self.root,
            age=self.root / 'age',
            recipients=self.root / 'recipient',
            mail_settings=self.config,
        )
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {'PGDATABASE': 'source'}).start()
        patch.object(recovery, 'database_state', return_value={}).start()
        patch.object(recovery, 'checked_attachments').start()
        self.connect = patch.object(recovery.psycopg, 'connect').start()
        patch.object(recovery.subprocess, 'run', side_effect=self.run_command).start()

    def run_command(self, command, **kwargs):
        if '--file' in command:
            Path(command[command.index('--file') + 1]).write_bytes(b'database')
        elif '--output' in command:
            shutil.copyfile(command[-1], command[command.index('--output') + 1])

    def restore(self):
        recovery.restore(
            SimpleNamespace(
                database='support_restore_test',
                files=self.root / 'restored',
                age=self.root / 'age',
                pg_bin=self.root,
                identity=self.root / 'identity',
                backup=self.archive,
            )
        )

    def test_settings_are_verified_and_restored_separately_without_activation(self):
        recovery._backup(self.args)
        with tarfile.open(self.archive) as archive:
            manifest = json.load(archive.extractfile('manifest.json'))
            self.assertEqual(manifest['files']['mail-settings.json'], recovery.digest(self.config))
        original = self.config.read_bytes()
        self.restore()
        self.assertEqual((self.root / 'support_restore_test-mail-settings.json').read_bytes(), original)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual((self.root / 'restored' / ('a' * 32)).read_bytes(), b'attachment')

    def test_old_backup_without_mail_settings_still_restores(self):
        self.config.unlink()
        recovery._backup(self.args)
        self.restore()
        self.assertFalse((self.root / 'support_restore_test-mail-settings.json').exists())

    def test_default_mail_settings_follow_native_pilot(self):
        state = self.root.resolve()
        for name in ('Database', 'Attachments', 'Configuration', 'Recovery', 'Logs', 'Backups'):
            (state / name).mkdir()
        expected = state / 'Configuration/mail-settings.json'
        expected.write_bytes(b'{"MAIL_FROM":"test@example.com"}')
        self.args.mail_settings = None
        self.args.files = state / 'Attachments'
        with patch.dict(
            os.environ,
            DJANGO_SETTINGS_MODULE='config.pilot',
            PORTAL_NATIVE_STATE_DIR=str(state),
            PRIVATE_ATTACHMENT_ROOT=str(self.args.files),
        ):
            recovery._backup(self.args)
        with tarfile.open(self.archive) as archive:
            self.assertEqual(archive.extractfile('mail-settings.json').read(), expected.read_bytes())

    def test_duplicate_settings_are_rejected_before_database_creation(self):
        recovery._backup(self.args)
        with tarfile.open(self.archive, 'a') as archive:
            self.config.write_text('changed', encoding='utf-8')
            archive.add(self.config, arcname='mail-settings.json')
        with self.assertRaisesRegex(ValueError, 'Unexpected backup member'):
            self.restore()
        self.connect.assert_not_called()

    def test_modified_settings_fail_the_manifest_check_before_database_creation(self):
        recovery._backup(self.args)
        unpacked = self.root / 'unpacked'
        with tarfile.open(self.archive) as archive:
            archive.extractall(unpacked, filter='data')
        (unpacked / 'mail-settings.json').write_text('changed', encoding='utf-8')
        with tarfile.open(self.archive, 'w') as archive:
            for source in unpacked.rglob('*'):
                if source.is_file():
                    archive.add(source, arcname=source.relative_to(unpacked).as_posix())
        with self.assertRaisesRegex(ValueError, 'Backup integrity check failed'):
            self.restore()
        self.connect.assert_not_called()

    def test_existing_recovered_settings_are_not_overwritten(self):
        recovery._backup(self.args)
        recovered = self.root / 'support_restore_test-mail-settings.json'
        recovered.write_text('keep', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'already exist'):
            self.restore()
        self.assertEqual(recovered.read_text(), 'keep')
        self.connect.assert_not_called()

    def test_settings_changed_during_backup_do_not_publish_an_archive(self):
        checks = 0

        def database_state(database):
            nonlocal checks
            checks += 1
            if checks == 2:
                self.config.write_text('{"MAIL_SMTP_PASSWORD": "changed"}', encoding='utf-8')
            return {}

        with patch.object(recovery, 'database_state', side_effect=database_state):
            with self.assertRaisesRegex(ValueError, 'Mail settings changed during backup'):
                recovery._backup(self.args)
        self.assertFalse(self.archive.exists())
        self.assertFalse(list(self.root.glob('portal-backup-*')))

    def test_unlisted_settings_are_rejected_before_database_creation(self):
        self.config.unlink()
        recovery._backup(self.args)
        self.config.write_text('{}', encoding='utf-8')
        with tarfile.open(self.archive, 'a') as archive:
            archive.add(self.config, arcname='mail-settings.json')
        with self.assertRaisesRegex(ValueError, 'missing from the backup manifest'):
            self.restore()
        self.connect.assert_not_called()

    def test_directory_in_place_of_settings_is_rejected(self):
        self.config.unlink()
        self.config.mkdir()
        with self.assertRaisesRegex(ValueError, 'Mail settings must be a regular file'):
            recovery._backup(self.args)
        self.assertFalse(self.archive.exists())
        self.connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
