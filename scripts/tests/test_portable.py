import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from deploy.docker.setup_portable import setup
from scripts.weekly_backup import configuration


class PortableTests(unittest.TestCase):
    @unittest.skipIf(os.name == 'nt', 'The Windows launcher has a separate PowerShell test.')
    def test_docker_is_local_until_lan_access_is_requested(self):
        launcher = Path(__file__).resolve().parents[2] / 'launchers/start-portable.sh'
        with tempfile.TemporaryDirectory() as folder:
            docker = Path(folder) / 'docker'
            docker.write_text('#!/bin/sh\necho "$PORTAL_BIND_ADDRESS $PORTAL_HOSTS"\n')
            docker.chmod(0o700)
            env = dict(os.environ, PATH=folder + os.pathsep + os.environ['PATH'])
            for flags, binding in (([], '127.0.0.1 localhost,127.0.0.1'), (['--lan'], '0.0.0.0 localhost,127.0.0.1,')):
                output = subprocess.check_output(['sh', launcher, *flags], env=env, text=True)
                self.assertEqual(sum(line.startswith(binding) for line in output.splitlines()), 3)
                if not flags:
                    self.assertNotIn('Same-network devices', output)

    def test_setup_preserves_credentials_and_key_when_hosts_change(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def run(command, **kwargs):
                if '-o' in command:
                    Path(command[-1]).write_text('private identity')
                return SimpleNamespace(stdout='age1test\n')

            with patch('deploy.docker.setup_portable.subprocess.run', side_effect=run):
                setup(root, 'localhost,192.168.1.8')
                self.assertIn('PORTAL_BASE_URL=http://127.0.0.1:8080', (root / 'portal.env').read_text())
                original = (root / 'portal.env').read_text().split('DJANGO_ALLOWED_HOSTS=')[0]
                code = (root / 'first-admin.txt').read_text().strip()
                self.assertGreaterEqual(len(code), 24)
                self.assertNotIn(code, original)
                self.assertIn(f'PORTAL_FIRST_ADMIN_SHA256={hashlib.sha256(code.encode()).hexdigest()}\n', original)
                setup(root, 'localhost,10.0.0.5')
                self.assertEqual((root / 'first-admin.txt').read_text().strip(), code)
                self.assertTrue((root / 'portal.env').read_text().startswith(original))
                self.assertIn('DJANGO_ALLOWED_HOSTS=localhost,10.0.0.5', (root / 'portal.env').read_text())
                self.assertEqual((root / 'backup-identity.txt').read_text(), 'private identity')
                (root / 'backup-identity.txt').unlink()
                with self.assertRaisesRegex(ValueError, 'identity is missing'):
                    setup(root, 'localhost')

    def test_existing_installations_do_not_gain_a_setup_code(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'portal.env').write_text('PGDATABASE=existing\n')
            (root / 'backup-identity.txt').write_text('private identity')
            with patch('deploy.docker.setup_portable.subprocess.run', return_value=SimpleNamespace(stdout='age1test')):
                setup(root, 'localhost')
            self.assertNotIn('PORTAL_FIRST_ADMIN', (root / 'portal.env').read_text())
            self.assertFalse((root / 'first-admin.txt').exists())

    def test_untrusted_host_input_is_rejected_before_writing(self):
        with tempfile.TemporaryDirectory() as folder:
            for host in ('*', 'http://host:8000', 'host\nPGPASSWORD=x', ''):
                with self.subTest(host=host), self.assertRaises(ValueError):
                    setup(Path(folder), host)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_backup_accepts_container_binary_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pg = root / 'bin'
            pg.mkdir()
            (pg / ('pg_dump.exe' if os.name == 'nt' else 'pg_dump')).touch()
            for name in ('age', 'recipient'):
                (root / name).touch()
            (root / 'private-attachments').mkdir()
            with patch.dict(
                os.environ,
                {
                    'PORTAL_PG_BIN': str(pg),
                    'PORTAL_BACKUP_AGE': str(root / 'age'),
                    'PORTAL_BACKUP_RECIPIENTS': str(root / 'recipient'),
                    'PRIVATE_ATTACHMENT_ROOT': str(root / 'private-attachments'),
                },
            ):
                backup = configuration(root, root)
                self.assertEqual(backup.pg_bin, pg)
                # Windows runners may supply a short (8.3) name for the temporary directory.
                self.assertEqual(backup.mail_settings, root.resolve() / '.local/mail-settings.json')


if __name__ == '__main__':
    unittest.main()
