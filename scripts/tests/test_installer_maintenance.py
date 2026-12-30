"""Exercise the Windows maintenance verifier with synthetic files, without running Setup."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HELPER = Path(__file__).resolve().parents[2] / 'deploy/windows/installer/src/maintenance_files.py'
PRODUCT = 'Ticket Support System'
MARKER = 'Application/.local/state-dir.txt'

# Trust only the fixture in this isolated interpreter. The packaged verifier stays byte-for-byte intact.
VERIFY = """
import runpy, sys
helper = runpy.run_path(sys.argv.pop(1))
previous = sys.argv.pop(1)
helper['OLD'][sys.argv.pop(1)] = helper['OLD'][previous]
helper['main']()
"""


def slot(folder, version):
    files = {'Application/manage.py': version.encode(), 'Launchers/maintenance_files.py': HELPER.read_bytes()}
    for name, contents in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    manifest = {
        'product': PRODUCT,
        'platform': 'Windows x64',
        'version': version,
        'file_sha256': {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    }
    raw = json.dumps(manifest).encode()
    (folder / 'Manifest.json').write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


@unittest.skipUnless(sys.platform == 'win32', 'The packaged verifier uses Windows file attributes.')
class InstallerMaintenanceTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app = root / 'Program Files' / PRODUCT
        self.stage = self.app.with_name(PRODUCT + ' - Maintenance')
        self.previous = self.app.with_name(PRODUCT + ' - Previous')
        self.replaced = self.app.with_name(PRODUCT + ' - Replaced')
        self.state = root / 'ProgramData' / PRODUCT
        self.data = {
            'database/record': b'row',
            'uploads/file': b'original',
            'backups/copy': b'snapshot',
            'Configuration/portal-logo.png': b'test picture',
        }
        for name, contents in self.data.items():
            path = self.state / name
            path.parent.mkdir(parents=True)
            path.write_bytes(contents)
        self.previous_pin = 'f162bce2381281f4d11c13ecb9e82170912fc503dbfc7c7263272d22b3afd8cc'
        self.old = slot(self.app, '0.3.3-preview')
        self.new = slot(self.stage, '0.6.0-preview')
        (self.app / MARKER).parent.mkdir()
        (self.app / MARKER).write_text(str(self.state), encoding='utf-8')

    def verify(self, expected, action='upgrade', phase='verify'):
        root = self.app if phase == 'finish' and action == 'repair' else self.stage
        command = [sys.executable, '-I', '-B', '-c', VERIFY, root / 'Launchers' / HELPER.name]
        command.extend((self.previous_pin, self.old))
        result = subprocess.run(command + [phase, action, self.app, self.state, self.new], timeout=20)
        self.assertEqual(result.returncode, expected)
        actual = {p.relative_to(self.state).as_posix(): p.read_bytes() for p in self.state.rglob('*') if p.is_file()}
        self.assertEqual(actual, self.data)
        if phase != 'verify':
            return
        marker = self.stage / MARKER
        if expected or action == 'uninstall':
            self.assertFalse(marker.exists())
        else:
            self.assertEqual(marker.read_text(encoding='utf-8'), str(self.state))

    def move(self, source, target):
        for path in (source, target):
            self.assertEqual(path.resolve().parent, self.app.parent)
        self.assertFalse(target.exists())
        source.rename(target)

    def activate_current(self):
        self.verify(0)
        self.move(self.app, self.previous)
        self.move(self.stage, self.app)
        self.assertEqual(slot(self.stage, '0.6.0-preview'), self.new)

    def test_upgrade_preserves_company_directory(self):
        self.verify(0)

    def test_upgrade_accepts_the_reviewed_build_30_manifest(self):
        self.previous_pin = '2d776f65dce0cff9c72abb1b17fab2a704a90c7b244ce0d268a11bd79cb078fe'
        self.old = slot(self.app, '0.5.0-preview')
        self.verify(0)

    def test_rejects_unrecognized_previous_manifest(self):
        self.old = '0' * 64
        self.verify(42)

    def test_rejects_redirected_state(self):
        (self.app / MARKER).write_text(str(self.stage), encoding='utf-8')
        self.verify(43)

    def test_rejects_modified_previous_code(self):
        (self.app / 'Application/manage.py').write_bytes(b'changed')
        self.verify(44)

    def test_rejects_unexpected_staged_file(self):
        (self.stage / '.env').write_bytes(b'unexpected')
        self.verify(53)
        self.verify(44, phase='clear')
        self.assertEqual((self.stage / '.env').read_bytes(), b'unexpected')

    def test_upgrade_leaves_interrupted_replacement_intact(self):
        self.replaced.mkdir()
        (self.replaced / 'interrupted').write_bytes(b'keep')
        self.verify(45)
        self.assertEqual((self.replaced / 'interrupted').read_bytes(), b'keep')

    def test_upgrade_rejects_unrecognized_rollback_folder(self):
        self.previous.mkdir()
        (self.previous / 'Manifest.json').write_bytes(b'unknown')
        self.verify(42)
        self.assertEqual((self.previous / 'Manifest.json').read_bytes(), b'unknown')

    def test_upgrade_accepts_a_recognized_rollback_folder_without_changing_it(self):
        self.assertEqual(slot(self.previous, '0.3.3-preview'), self.old)
        marker = self.previous / MARKER
        marker.parent.mkdir()
        marker.write_text(str(self.state), encoding='utf-8')
        (self.previous / 'custom.txt').write_bytes(b'keep')
        self.verify(0)
        self.assertEqual((self.previous / 'custom.txt').read_bytes(), b'keep')
        self.assertEqual(marker.read_text(encoding='utf-8'), str(self.state))

    def test_repair_requires_the_current_version(self):
        self.verify(42, 'repair')

    def test_repair_saves_modified_files_and_keeps_rollback(self):
        self.activate_current()
        code = 'Application/manage.py'
        (self.app / code).write_bytes(b'changed')
        self.verify(0, 'repair')
        self.move(self.app, self.replaced)
        self.move(self.stage, self.app)
        self.verify(46, 'repair', 'finish')
        (saved,) = self.app.parent.glob(PRODUCT + ' - Replaced - Saved *')
        self.assertEqual((saved / code).read_bytes(), b'changed')
        self.assertEqual((self.app / code).read_bytes(), b'0.6.0-preview')
        self.assertEqual((self.previous / code).read_bytes(), b'0.3.3-preview')

    def test_uninstall_retains_unknown_files_from_both_versions(self):
        self.activate_current()
        (self.app / 'custom.txt').write_bytes(b'current')
        (self.previous / 'custom.txt').write_bytes(b'previous')
        self.verify(0, 'uninstall')
        self.move(self.app, self.replaced)
        self.verify(46, 'uninstall', 'finish')
        for folder, expected in ((self.replaced, b'current'), (self.previous, b'previous')):
            (saved,) = self.app.parent.glob(folder.name + ' - Saved *')
            self.assertEqual(list(saved.iterdir()), [saved / 'custom.txt'])
            self.assertEqual((saved / 'custom.txt').read_bytes(), expected)

    def test_clean_uninstall_allows_reconnect_to_retained_state(self):
        self.activate_current()
        self.verify(0, 'uninstall')
        self.move(self.app, self.replaced)
        self.verify(0, 'uninstall', 'finish')
        self.assertEqual(list(self.app.parent.iterdir()), [self.stage])
        self.verify(0, 'reconnect')

    def test_reconnect_refuses_active_or_rollback_folder(self):
        self.verify(45, 'reconnect')
        self.move(self.app, self.previous)
        self.verify(45, 'reconnect')

    def test_uninstall_rejects_hard_link_to_company_file(self):
        (self.app / 'linked').hardlink_to(self.state / 'uploads/file')
        self.verify(41, 'uninstall')
