"""Check the native Windows import preflight with disposable folders and no database process."""

from contextlib import redirect_stdout
import io
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SRC = Path(__file__).resolve().parents[2] / 'deploy/windows/installer/src'


@unittest.skipUnless(sys.platform == 'win32', 'The native importer checks Windows drive paths and file attributes.')
class InstallerImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The packaged importer adds its launcher folder to sys.path to load provision.py.
        with patch.object(sys, 'path', sys.path.copy()), patch.dict(sys.modules):
            sys.modules.pop('provision', None)
            cls.native = runpy.run_path(str(SRC / 'import_portal.py'))

    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'TSS-Trial-000000000000'
        self.app = base / 'Existing'
        self.source = base / 'Existing Data'
        self.target = base / 'New Data'
        self.target.mkdir(parents=True)
        package = base / 'Program Files' / 'Ticket Support System'
        self.enterContext(patch.object(self.native['p'], 'ROOT', package))
        self.enterContext(patch.object(self.native['p'], 'APP', package / 'Application'))
        for app in (self.app, package / 'Application'):
            for module in ('accounts', 'tickets', 'mail_integration'):
                folder = app / module / 'migrations'
                folder.mkdir(parents=True)
                (folder / '0001_initial.py').touch()
        (self.app / 'manage.py').touch()
        self.marker = self.app / '.local/state-dir.txt'
        self.marker.parent.mkdir()
        self.marker.write_text(str(self.source), encoding='utf-8')
        for name in self.native['FOLDERS']:
            (self.source / name).mkdir(parents=True)
        self.mode = self.source / 'Configuration/open-mode.txt'
        self.mode.write_bytes(b'native')
        self.cluster = self.source / 'Database'
        (self.cluster / 'PG_VERSION').write_bytes(b'17\n')
        (self.cluster / 'pg_tblspc').mkdir()

    def locate(self):
        with redirect_stdout(io.StringIO()):
            return self.native['locate'](self.app, self.target, trial=True)

    def tearDown(self):
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertEqual(self.marker.read_text(encoding='utf-8'), str(self.source))

    def test_accepts_stopped_native_postgres_17(self):
        source, marker, _ = self.locate()
        self.assertEqual((source, marker), (self.source, self.marker))

    def test_import_preserves_only_the_selected_private_configuration_files(self):
        source, marker, version = self.locate()
        config = source / 'Configuration'
        logo = config / 'portal-logo.png'
        logo.write_bytes(b'test picture')
        (config / 'mail-settings.json').write_bytes(b'{}')
        (config / 'unrelated.png').write_bytes(b'leave in source')
        destination = self.target.parent / 'Copy'
        destination.mkdir()
        migrate = self.native['migrate']
        # Stop after the verified file copies, before reading settings or starting any database.
        with patch.dict(migrate.__globals__, settings=Mock(side_effect=StopIteration)):
            with self.assertRaises(StopIteration), redirect_stdout(io.StringIO()):
                migrate(source, marker, version, destination, destination / 'scratch', 49001)
        copied = {path.name: path.read_bytes() for path in (destination / 'Configuration').iterdir()}
        self.assertEqual(copied, {'portal-logo.png': b'test picture', 'mail-settings.json': b'{}'})
        self.assertEqual(logo.read_bytes(), b'test picture')

    def test_import_keeps_custom_mail_links_but_drops_the_old_generated_origin(self):
        config = self.source / 'Configuration'
        (config / 'web-port.txt').write_bytes(b'49001')
        values = {
            'PGHOST': '127.0.0.1',
            'PGPORT': '49002',
            'PGUSER': 'trial',
            'PGDATABASE': 'trial',
            'PGPASSWORD': 'synthetic',
            'DJANGO_SECRET_KEY': 'synthetic',
            'MAIL_SENT_FOLDER': 'TrialSent',
        }
        module = SimpleNamespace(MAIL_KEYS=('PORTAL_BASE_URL', 'MAIL_SENT_FOLDER'))
        with patch.dict(sys.modules, {'mail_integration.configuration': module}):
            for url in ('http://127.0.0.1:49001', 'https://support.example.invalid', 'http://127.0.0.1:49003'):
                with self.subTest(url=url):
                    file = config / 'dev-env.ps1'
                    file.unlink(missing_ok=True)
                    self.native['write_env'](file, dict(values, PORTAL_BASE_URL=url))
                    original, mail = self.native['settings'](self.source, self.source, self.marker, {})
                    self.assertEqual(original['PORTAL_BASE_URL'], url)
                    expected = {'MAIL_SENT_FOLDER': 'TrialSent'}
                    if url != 'http://127.0.0.1:49001':
                        expected['PORTAL_BASE_URL'] = url
                    self.assertEqual(mail, expected)

    def test_rejects_docker_mode(self):
        self.mode.write_bytes(b'docker')
        with self.assertRaises(ValueError):
            self.locate()

    def test_rejects_different_migration_set(self):
        (self.app / 'tickets/migrations/0002_extra.py').touch()
        with self.assertRaises(ValueError):
            self.locate()

    def test_rejects_other_postgres_major(self):
        (self.cluster / 'PG_VERSION').write_bytes(b'16\n')
        with self.assertRaises(ValueError):
            self.locate()

    def test_rejects_running_recovering_or_incomplete_database(self):
        for name in ('postmaster.pid', 'standby.signal', 'recovery.signal', 'backup_label'):
            with self.subTest(name=name):
                flag = self.cluster / name
                flag.touch()
                try:
                    with self.assertRaises(ValueError):
                        self.locate()
                    self.assertTrue(flag.exists())
                finally:
                    flag.unlink()

    def test_rejects_external_tablespaces(self):
        (self.cluster / 'pg_tblspc/12345').touch()
        with self.assertRaises(ValueError):
            self.locate()
