"""Exercise the deployment CLI only against disposable, offline installations."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


TOOL = Path(__file__).resolve().parents[2] / 'deploy' / 'layout' / 'portal_layout.py'
CURRENT, PREVIOUS = 'a' * 40, 'b' * 40
SECRET = 'fixture-only-do-not-display'


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def inventory(root):
    return {p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}


class PortalLayoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.host = self.tmp / 'private host'
        self.home = self.tmp / 'portal admin'
        self.home.mkdir(mode=0o700)
        if os.name == 'nt':
            probe = self.tmp / 'link'
            try:
                probe.symlink_to(self.home, target_is_directory=True)
            except OSError as exc:
                if exc.winerror == 1314:
                    self.skipTest('Windows account lacks permission to create symbolic links')
                raise
            probe.unlink()

    def fixture(self, profile='windows'):
        self.profile = profile
        windows = profile == 'windows'
        for commit in (CURRENT, PREVIOUS):
            name = commit if windows else commit[:7]
            release = self.host / 'releases' / name
            write(release / 'manage.py', '# checkout ' + commit)
            write(release / 'requirements.txt', '')
            files = {p.as_posix(): digest for p, digest in inventory(release).items()}
            if windows:
                write(release / '.venv/Scripts/python.exe', 'fixture')
                receipt = self.host / 'ops' / f'release-{commit}.json'
            else:
                (self.host / 'public-static' / name).mkdir(parents=True)
                receipt = self.host / 'backups' / f'pre-{name}' / 'release.json'
            write(receipt, json.dumps({'commit': commit, 'sha256' if windows else 'files': files}))
        if windows:
            for path in ('data/logs', 'data/backups', 'data/staticfiles', 'data/attachments'):
                (self.host / path).mkdir(parents=True)
            write(self.host / 'config/production.env', f'PASSWORD={SECRET}')
            self.set_active(CURRENT, PREVIOUS)
        else:
            for path in ('state/attachments', 'state/config'):
                (self.host / path).mkdir(parents=True)
            write(self.host / 'venv-20261207/bin/python', 'fixture')
            release = (self.host / 'releases' / CURRENT[:7]).as_posix()
            python = (self.host / 'venv-20261207/bin/python').as_posix()
            write(self.host / 'portal.env', f'PASSWORD={SECRET}\nPYTHONPATH={release}\n')
            for name in ('run-web.sh', 'run-mail.sh', 'manage-release.sh', 'start-mail.py'):
                write(self.host / name, f'cd {release}\nexec {python}\n')
            static = (self.host / 'public-static' / CURRENT[:7]).as_posix()
            write(self.host / 'deployment_settings.py', f'STATIC_ROOT = "{static}"\n')

    def set_active(self, active, previous):
        paths = {
            'Active': str(self.host / 'releases' / active),
            'Previous': str(self.host / 'releases' / previous),
            'State': str(self.host / 'data'),
        }
        write(self.host / 'config/deployment.json', json.dumps(paths))

    def cli(self, action, *args, ok=True):
        script = self.home / 'portal.py'
        if action == 'install':
            script = TOOL
            args = ('--home', self.home, '--root', self.host, '--profile', self.profile)
            if self.profile == 'linux':
                args += ('--previous', PREVIOUS)
        result = subprocess.run(
            [sys.executable, '-I', '-B', script, action, *args],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            timeout=30,
        )
        output = result.stdout + result.stderr
        self.assertNotIn(SECRET, output)
        self.assertEqual(result.returncode == 0, ok, output)
        return result.stdout.strip()

    def round_trip(self, profile):
        self.fixture(profile)
        before = inventory(self.host)
        self.cli('install')
        self.cli('install')
        self.cli('check')
        for name in ('current', 'previous'):
            self.assertTrue((self.home / 'runtime' / name).is_dir())
            self.assertTrue((self.home / 'releases' / name).is_dir())
        for name in ('data', 'logs', 'backups', 'static', 'config'):
            self.assertTrue((self.home / name).is_dir())
        active = self.host / 'releases' / (CURRENT if profile == 'windows' else CURRENT[:7])
        self.assertEqual(Path(self.cli('path', 'current')), active)
        self.cli('remove')
        self.assertFalse(os.path.lexists(self.home / 'releases/current'))
        self.assertEqual(before, inventory(self.host))

    def test_windows_install_and_remove(self):
        self.round_trip('windows')

    def test_linux_install_and_remove(self):
        self.round_trip('linux')

    def test_release_switch_requires_refresh(self):
        self.fixture()
        self.cli('install')
        self.set_active(PREVIOUS, CURRENT)
        self.cli('check', ok=False)
        self.cli('refresh')
        self.cli('check')
        self.assertEqual((self.home / 'releases/current').resolve(), self.host / 'releases' / PREVIOUS)
        self.assertEqual((self.home / 'releases/previous').resolve(), self.host / 'releases' / CURRENT)

    def test_linux_conflicting_launchers_are_rejected(self):
        self.fixture('linux')
        mail = self.host / 'run-mail.sh'
        write(mail, mail.read_text(encoding='utf-8').replace(CURRENT[:7], PREVIOUS[:7]))
        self.cli('install', ok=False)
        self.assertFalse(os.path.lexists(self.home / 'releases/current'))

    def test_windows_manifest_cannot_select_an_external_copy(self):
        self.fixture()
        checkout = self.host / 'releases' / CURRENT
        moved = self.tmp / CURRENT
        checkout.rename(moved)
        self.set_active(moved, PREVIOUS)
        self.cli('install', ok=False)
        self.assertFalse(os.path.lexists(self.home / 'releases/current'))

    @unittest.skipIf(os.name == 'nt', 'Windows uses its own access controls')
    def test_public_admin_directory_is_rejected(self):
        self.fixture()
        self.home.chmod(0o755)
        self.cli('install', ok=False)
        self.assertFalse(any(self.home.iterdir()))

    def test_tampered_source_and_extra_rollback_file_are_rejected(self):
        self.fixture()
        checkout = self.host / 'releases' / CURRENT / 'manage.py'
        original = checkout.read_bytes()
        write(checkout, SECRET)
        self.cli('install', ok=False)
        checkout.write_bytes(original)
        self.cli('install')
        write(self.host / 'releases' / PREVIOUS / 'extra.py', SECRET)
        self.cli('check', ok=False)

    def test_install_does_not_overwrite_foreign_files(self):
        self.fixture()
        conflict = self.home / 'releases/current'
        write(conflict, SECRET)
        self.cli('install', ok=False)
        self.assertEqual(conflict.read_text(encoding='utf-8'), SECRET)

    def test_remove_refuses_replaced_link_and_does_not_follow_it(self):
        self.fixture()
        self.cli('install')
        other = self.tmp / 'other'
        write(other / 'keep', SECRET)
        link = self.home / 'releases/current'
        link.unlink()
        link.symlink_to(other, target_is_directory=True)
        self.cli('remove', ok=False)
        self.assertEqual((other / 'keep').read_text(encoding='utf-8'), SECRET)
        self.assertEqual(link.resolve(), other)

    def test_linux_shared_environment_requires_compatible_dependencies(self):
        self.fixture('linux')
        path = self.host / 'releases' / PREVIOUS[:7] / 'requirements.txt'
        write(path, 'legacy==1\n')
        receipt = self.host / 'backups' / f'pre-{PREVIOUS[:7]}' / 'release.json'
        info = json.loads(receipt.read_text())
        info['files']['requirements.txt'] = hashlib.sha256(path.read_bytes()).hexdigest()
        write(receipt, json.dumps(info))
        self.cli('install', ok=False)
        self.assertFalse(any(self.home.iterdir()))

    def test_linux_rollback_and_refresh(self):
        self.fixture('linux')
        self.cli('install')
        for name in (
            'run-web.sh',
            'run-mail.sh',
            'manage-release.sh',
            'start-mail.py',
            'portal.env',
            'deployment_settings.py',
        ):
            path = self.host / name
            write(path, path.read_text().replace(CURRENT[:7], PREVIOUS[:7]))
        self.cli('check', ok=False)
        self.cli('refresh')
        self.assertEqual(Path(self.cli('path', 'previous')), self.host / 'releases' / CURRENT[:7])
        self.assertEqual((self.home / 'static').resolve(), self.host / 'public-static' / PREVIOUS[:7])
