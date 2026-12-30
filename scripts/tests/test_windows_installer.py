"""Check the Windows release pins and leak guards without running an installer."""

import hashlib
from pathlib import Path
import runpy
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SRC = Path(__file__).resolve().parents[2] / 'deploy/windows/installer/src'


class InstallerChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Shallow CI checkouts need a synthetic marker instead of the pinned historical Git tree.
        marker = SimpleNamespace(source_brand=lambda revision: 'fixture-brand')
        with patch.dict('sys.modules', source_brand=marker):
            cls.audit = runpy.run_path(str(SRC / 'privacy.py'))
            cls.stage = runpy.run_path(str(SRC / 'stage.py'))

    def test_packaged_source_bytes_match_reviewed_release(self):
        source = runpy.run_path(str(SRC.parent / 'bundle/application.py'))
        self.assertTrue(source['selected']('VERSION'))
        self.assertEqual(source['REVISION'], self.audit['COMMIT'])
        version = (SRC.parents[3] / 'VERSION').read_text(encoding='ascii').strip()
        self.assertEqual(self.audit['EXE'].name, f'TicketSupportSetup-{version}-x64.exe')
        self.assertIn(f'AppVersion={version}', (SRC / 'setup.iss').read_text(encoding='utf8').splitlines())
        self.assertEqual(self.audit['COMMIT'], self.stage['SOURCE'])
        self.assertEqual(self.audit['ZIP_SHA'], self.stage['BASE_SHA'])
        self.assertEqual(self.audit['ADDITIONS'].keys(), self.stage['EXTRA'].keys())
        files = dict(self.audit['INNO'])
        for name, sha in self.audit['ADDITIONS'].items():
            if name.startswith('Launchers/'):
                self.assertEqual(self.stage['EXTRA'][name], 'src/' + Path(name).name)
                files[Path(name).name] = sha
        for name, expected in files.items():
            with self.subTest(name=name):
                self.assertEqual(hashlib.sha256((SRC / name).read_bytes()).hexdigest(), expected)

    def test_privacy_probes_and_rejected_files(self):
        self.audit['probe']()
        for name, content in (
            ('Application/.env', b''),
            ('Runtime/pgdata/PG_VERSION', b'17'),
            ('Launchers/backup-identity.txt', b''),
            (self.audit['SSH_PARSER'], b'modified vendor file'),
            ('Runtime/other.py', b'-----BEGIN OPENSSH ' + b'PRIVATE KEY-----'),
            ('Application/page.html', 'fixture-brand'.encode('utf-16le')),
            ('Application/../outside.py', b''),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.stage['scan'](name, content)
