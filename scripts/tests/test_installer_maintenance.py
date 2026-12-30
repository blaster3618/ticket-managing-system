"""Exercise the Windows upgrade verifier with synthetic files, without running Setup."""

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
previous = 'f162bce2381281f4d11c13ecb9e82170912fc503dbfc7c7263272d22b3afd8cc'
helper['OLD'][sys.argv.pop(1)] = helper['OLD'][previous]
helper['main']()
"""


def slot(folder, version):
    files = {'Application/manage.py': version.encode(), 'Launchers/maintenance_files.py': HELPER.read_bytes()}
    for name, contents in files.items():
        path = folder / name
        path.parent.mkdir(parents=True)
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
        self.state = root / 'ProgramData' / PRODUCT
        self.state.mkdir(parents=True)
        (self.state / 'sentinel').write_bytes(b'original')
        self.old = slot(self.app, '0.3.3-preview')
        self.new = slot(self.stage, '0.5.0-preview')
        (self.app / MARKER).parent.mkdir()
        (self.app / MARKER).write_text(str(self.state), encoding='utf-8')

    def verify(self, expected):
        command = [sys.executable, '-I', '-B', '-c', VERIFY, self.stage / 'Launchers' / HELPER.name, self.old]
        result = subprocess.run(command + ['verify', 'upgrade', self.app, self.state, self.new], timeout=20)
        self.assertEqual(result.returncode, expected)
        self.assertEqual(list(self.state.iterdir()), [self.state / 'sentinel'])
        self.assertEqual((self.state / 'sentinel').read_bytes(), b'original')
        marker = self.stage / MARKER
        if expected:
            self.assertFalse(marker.exists())
        else:
            self.assertEqual(marker.read_text(encoding='utf-8'), str(self.state))

    def test_upgrade_preserves_company_directory(self):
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
