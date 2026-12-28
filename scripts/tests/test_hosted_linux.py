"""Exercise a complete grouped installation and both switch directions using synthetic launchers."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from deploy.layout.prepare_hosted import ENV_FILES, SCRIPTS, prepare
from scripts.tests import test_portal_layout as fixtures
from scripts.tests.test_portal_layout import CURRENT, PREVIOUS


@unittest.skipUnless(os.name == 'posix', 'Hosted Linux')
class GroupedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.host = self.tmp / 'portal'
        self.home = self.tmp / 'admin'
        self.home.mkdir(mode=0o700)
        self.stage = self.host / 'staging' / 'grouped'
        fixtures.PortalLayoutTests.fixture(self, 'linux')
        self.stage.parent.mkdir(mode=0o700)
        self.ops = self.host / 'ops'
        self.config = self.host / 'config'
        for name in ENV_FILES:
            (self.host / name).write_text(f'PYTHONPATH={self.host}:{self.host}/releases/aaaaaaa\n')
        for name in SCRIPTS:
            env = 'db.env' if name == 'start-postgres.sh' else 'portal.env'
            text = f'#!/bin/sh\n. {self.host}/{env}\ncd {self.host}/releases/aaaaaaa\n'
            (self.host / name).write_text(text + f'exec {self.host}/venv-20261207/bin/python\n')
        for name in ('serve.py', 'cloudflare-networks.txt'):
            (self.host / name).write_text('')
        (self.host / 'edge.py').write_text(f'LIST = "{self.host}/cloudflare-networks.txt"\n')
        (self.host / 'start-web.py').write_text(
            'SERVER = BASE / "serve.py"\nRUN = BASE / "run-web.sh"\nLOG = STATE / "portal.log"\n'
        )
        (self.host / 'start-mail.py').write_text(
            'from pathlib import Path\nimport subprocess, sys\n'
            f'BASE = Path({str(self.host)!r})\nSTATE = BASE / "state"\nPYTHON = {sys.executable!r}\n'
            'RUN = BASE / "run-mail.sh"\nMANAGE = BASE / "manage-release.sh"\n'
            'LOG = STATE / "mail-worker.log"\nEVENTS = STATE / "mail-supervisor.log"\n'
            'RELEASE = BASE / "releases/aaaaaaa"\n'
            'def main(a): pass\nif __name__ == "__main__":\n    main(sys.argv[1] if len(sys.argv)>1 else "start")\n'
        )

    def group(self):
        prepare(self.host, self.home, self.stage, 'edge.py')
        for name in ('ops', 'config'):
            (self.stage / name).rename(self.host / name)
        (self.host / 'state/logs').mkdir()
        for name in ('start-services.sh', 'manage-release.sh'):
            path = self.stage / name
            self.assertIn(f'/ops/{name}', path.read_text())
        self.assertIn(f'{self.config}/db.env', (self.ops / 'start-postgres.sh').read_text())
        self.assertEqual((self.stage / 'portal.py').read_bytes(), fixtures.TOOL.read_bytes())
        self.assertIn('BASE / "ops" / "serve.py"', (self.ops / 'start-web.py').read_text())
        self.assertIn('STATE / "logs" / "mail-worker.log"', (self.ops / 'start-mail.py').read_text())
        self.assertEqual((self.config / 'portal.env').stat().st_mode & 0o777, 0o600)
        self.assertIn(f'PYTHONPATH={self.host}/ops:', (self.config / 'portal.env').read_text())
        fixtures.PortalLayoutTests.cli(self, 'install')

    def test_switch_then_rollback(self):
        self.group()
        self.assertEqual(fixtures.PortalLayoutTests.cli(self, 'path', 'logs'), str(self.host / 'state/logs'))
        self.assertEqual(fixtures.PortalLayoutTests.cli(self, 'path', 'settings'), str(self.config / 'portal.env'))
        for first, second in [(CURRENT, PREVIOUS), (PREVIOUS, CURRENT)]:
            for name in (
                'manage-release.sh',
                'run-mail.sh',
                'run-web.sh',
                'start-mail.py',
                'deployment_settings.py',
                'portal.env',
            ):
                path = (self.config if name == 'portal.env' else self.ops) / name
                path.write_text(path.read_text().replace(first[:7], second[:7]))
            args = [sys.executable, '-B', self.ops / 'start-mail.py']
            subprocess.run([*args, '--status'], check=True)
            self.assertEqual((self.home / 'releases/current').resolve().name, first[:7])
            subprocess.run(args, check=True)
            fixtures.PortalLayoutTests.cli(self, 'check')
            self.assertEqual((self.home / 'releases/current').resolve().name, second[:7])
            self.assertEqual((self.home / 'releases/previous').resolve().name, first[:7])
            self.assertEqual((self.home / 'static').resolve().name, second[:7])
            record = json.loads((self.home / 'layout.json').read_text())
            self.assertEqual(record['commits'], {'current': second, 'previous': first})

    def test_drift_never_updates_links(self):
        self.group()
        path = self.ops / 'run-mail.sh'
        path.write_text(path.read_text().replace('aaaaaaa', 'bbbbbbb'))
        result = subprocess.run([sys.executable, '-B', self.ops / 'start-mail.py'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.home / 'releases/current').resolve().name, 'aaaaaaa')

    def test_reject_existing_or_linked_destinations(self):
        self.ops.symlink_to(self.tmp)
        with self.assertRaises(ValueError):
            prepare(self.host, self.home, self.stage, 'edge.py')
        self.assertFalse(self.stage.exists())
