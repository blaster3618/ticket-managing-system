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
REPAIR_DRAFTS = (
    'aaa57890f754f0ef1043e1061873fe67272ee82e1f898a3c5b779495ee520889',
    '00a9197683634164e532179b947d343df03367adc9925ae2a109e28be4538588',
    'ae415b8d6a81e82e5e9e0ad6bfcba25a00b6db53742f14f4580e0e079ac63686',
)
PREVIEW_060 = 'f11d560ccfefe2a725f4a6e861bcef4653ad51ea18536c8b3a104631b1f3a8ad'
SIDEBAR_CSS = 'Application/static/company-photos.css'
ORIGINAL_CSS = 'bd5ef69615ade9e133483b1bbbf29185e00a944a49688f8fb32ea338d03dff6e'

# Trust only the fixture in this isolated interpreter. The packaged verifier stays byte-for-byte intact.
VERIFY = """
import runpy, sys
helper = runpy.run_path(sys.argv.pop(1))
previous = sys.argv.pop(1)
fixture = sys.argv.pop(1)
drafts = helper['REPAIR_DRAFTS']
if previous in drafts:
    helper['main'].__globals__['REPAIR_DRAFTS'] = tuple(fixture if pin == previous else pin for pin in drafts)
elif previous in helper['OLD']:
    helper['OLD'][fixture] = helper['OLD'][previous]
if previous == helper['PREVIEW_060']:
    helper['inventory'].__globals__['PREVIEW_060'] = fixture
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
        self.new = slot(self.stage, '1.0.0')
        (self.app / MARKER).parent.mkdir()
        (self.app / MARKER).write_text(str(self.state), encoding='utf-8')

    def verify(self, expected, action='upgrade', phase='verify'):
        root = self.app if phase == 'finish' and action != 'uninstall' else self.stage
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
        self.assertEqual(slot(self.stage, '1.0.0'), self.new)

    def saved_rollback(self, stamp):
        folder = self.previous.with_name(self.previous.name + ' - Saved ' + stamp)
        self.assertEqual(slot(folder, '0.3.3-preview'), self.old)
        marker = folder / MARKER
        marker.parent.mkdir()
        marker.write_text(str(self.state), encoding='utf-8')
        return folder

    def test_upgrade_preserves_company_directory(self):
        self.verify(0)

    def test_upgrade_accepts_the_reviewed_build_30_manifest(self):
        self.previous_pin = '2d776f65dce0cff9c72abb1b17fab2a704a90c7b244ce0d268a11bd79cb078fe'
        self.old = slot(self.app, '0.5.0-preview')
        self.verify(0)

    def test_upgrade_accepts_only_unmodified_060_application_files(self):
        self.previous_pin = PREVIEW_060
        self.old = slot(self.app, '0.6.0-preview')
        (self.app / 'Application/manage.py').write_bytes(b'changed')
        self.verify(44)
        (self.app / 'Application/manage.py').write_bytes(b'0.6.0-preview')
        self.verify(0)

    def install_sidebar_fixture(self, expected=ORIGINAL_CSS):
        slot(self.app, '0.6.0-preview' if self.previous_pin == PREVIEW_060 else '0.3.3-preview')
        manifest = self.app / 'Manifest.json'
        meta = json.loads(manifest.read_bytes())
        meta['file_sha256'][SIDEBAR_CSS] = expected
        manifest.write_bytes(json.dumps(meta).encode())
        self.old = hashlib.sha256(manifest.read_bytes()).hexdigest()
        sidebar = self.app / SIDEBAR_CSS
        sidebar.parent.mkdir()
        source = Path(__file__).resolve().parents[2] / 'static/company-photos.css'
        reviewed = source.read_bytes().replace(b'\r\n', b'\n')
        self.assertEqual(
            hashlib.sha256(reviewed).hexdigest(), 'f0eb28d5057cbd39e29ec0d4899cad7dac9e6fd9b926e7e5e5c83d66c3d7719a'
        )
        sidebar.write_bytes(reviewed)
        return sidebar

    def test_only_the_exact_reviewed_060_sidebar_hotfix_is_accepted(self):
        self.previous_pin = PREVIEW_060
        sidebar = self.install_sidebar_fixture()
        approved = sidebar.read_bytes()
        sidebar.write_bytes(approved + b' ')
        self.verify(44)
        sidebar.write_bytes(approved)
        self.verify(0)

    def test_sidebar_hotfix_requires_the_original_manifest_entry(self):
        self.previous_pin = PREVIEW_060
        self.install_sidebar_fixture(expected='0' * 64)
        self.verify(44)

    def test_sidebar_hotfix_is_not_an_exception_for_other_releases(self):
        self.install_sidebar_fixture()
        self.verify(44)

    def test_sidebar_hotfix_must_be_a_plain_unlinked_file(self):
        self.previous_pin = PREVIEW_060
        sidebar = self.install_sidebar_fixture()
        (self.app.parent / 'linked.css').hardlink_to(sidebar)
        self.verify(41)

    def test_upgrade_prunes_only_older_timestamped_rollbacks_after_success(self):
        recent = self.saved_rollback('20261230-150000')
        earlier = self.saved_rollback('20261201-010101')
        manual = self.saved_rollback('manual')
        self.activate_current()
        self.assertTrue(recent.exists() and earlier.exists())
        self.verify(0, 'upgrade', 'finish')
        self.assertFalse(recent.exists() or earlier.exists())
        for folder in (self.previous, manual):
            self.assertEqual((folder / 'Application/manage.py').read_bytes(), b'0.3.3-preview')
        self.assertEqual((self.app / 'Application/manage.py').read_bytes(), b'1.0.0')

    def test_upgrade_defers_changed_unknown_and_linked_rollbacks(self):
        changed = self.saved_rollback('20261230-150000')
        (changed / 'Application/manage.py').write_bytes(b'changed')
        extra = self.saved_rollback('20261230-160000')
        (extra / 'custom.txt').write_bytes(b'custom')
        linked = self.saved_rollback('20261230-170000')
        (linked / 'linked').hardlink_to(self.state / 'uploads/file')
        unknown = self.saved_rollback('20261230-180000')
        (unknown / 'Manifest.json').write_bytes(b'unknown')
        foreign = self.saved_rollback('20261230-190000')
        (foreign / MARKER).write_text(str(self.stage), encoding='utf-8')
        clean = self.saved_rollback('20261230-200000')
        self.activate_current()
        self.verify(46, 'upgrade', 'finish')
        self.assertFalse(clean.exists())
        for folder in (changed, extra, linked, unknown, foreign):
            self.assertTrue((folder / 'Manifest.json').is_file())
            self.assertTrue((folder / 'Launchers' / HELPER.name).is_file())
        self.assertEqual((changed / 'Application/manage.py').read_bytes(), b'changed')
        self.assertEqual((extra / 'custom.txt').read_bytes(), b'custom')
        self.assertEqual((linked / 'linked').read_bytes(), b'original')
        self.assertEqual((unknown / 'Manifest.json').read_bytes(), b'unknown')

    def test_pruning_requires_intact_active_and_rollback_versions(self):
        older = self.saved_rollback('20261230-150000')
        self.activate_current()
        for folder in (self.app, self.previous):
            with self.subTest(folder=folder.name):
                code = folder / 'Application/manage.py'
                old = code.read_bytes()
                code.write_bytes(b'changed')
                self.verify(44, 'upgrade', 'finish')
                self.assertTrue((older / 'Manifest.json').is_file())
                code.write_bytes(old)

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

    def test_setup_and_verifier_recognize_the_same_drafts(self):
        setup = HELPER.with_name('setup.iss').read_text(encoding='utf-8')
        pins = '|'.join(REPAIR_DRAFTS)
        self.assertIn(f'#define RepairManifests "{pins}"', setup.splitlines())

    def original_draft(self, pin=REPAIR_DRAFTS[0]):
        self.previous_pin = pin
        slot(self.app, '1.0.0')
        manifest = self.app / 'Manifest.json'
        manifest.write_bytes(manifest.read_bytes() + b'\n')
        self.old = hashlib.sha256(manifest.read_bytes()).hexdigest()
        self.assertNotEqual(self.old, self.new)
        return manifest

    def test_original_draft_can_be_repaired_but_not_upgraded_or_modified(self):
        self.original_draft()
        self.verify(42, 'upgrade')
        self.verify(42, 'modify')
        self.verify(0, 'repair')
        self.move(self.app, self.replaced)
        self.move(self.stage, self.app)
        self.verify(0, 'repair', 'finish')
        self.assertEqual(list(self.app.parent.iterdir()), [self.app])

    def test_second_draft_allows_only_repair_and_uninstall(self):
        self.original_draft(REPAIR_DRAFTS[1])
        self.verify(42, 'upgrade')
        self.verify(42, 'modify')
        self.verify(0, 'uninstall')
        self.verify(0, 'repair')

    def test_previous_launcher_supports_repair_or_uninstall_only(self):
        self.original_draft(REPAIR_DRAFTS[2])
        self.verify(42, 'upgrade')
        self.verify(42, 'modify')
        self.verify(0, 'uninstall')
        self.verify(0, 'repair')

    def test_original_draft_uninstalls_and_reconnects_with_current_setup(self):
        self.original_draft()
        self.verify(0, 'uninstall')
        self.move(self.app, self.replaced)
        self.verify(0, 'uninstall', 'finish')
        self.assertEqual(list(self.app.parent.iterdir()), [self.stage])
        self.verify(0, 'reconnect')

    def test_other_same_version_manifest_and_original_draft_staging_are_rejected(self):
        manifest = self.original_draft()
        original = manifest.read_bytes()
        manifest.write_bytes(original + b'\n')
        self.verify(42, 'repair')
        self.verify(42, 'uninstall')
        (self.stage / 'Manifest.json').write_bytes(original)
        self.verify(53, 'repair')
        self.verify(42, 'repair', 'clear')

    def test_repair_requires_the_current_version(self):
        self.verify(42, 'repair')

    def test_modify_requires_intact_current_files_and_keeps_the_rollback(self):
        self.verify(42, 'modify')
        self.activate_current()
        code = self.app / 'Application/manage.py'
        code.write_bytes(b'changed')
        self.verify(44, 'modify')
        code.write_bytes(b'1.0.0')
        self.verify(0, 'modify')
        self.assertEqual((self.previous / 'Application/manage.py').read_bytes(), b'0.3.3-preview')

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
        self.assertEqual((self.app / code).read_bytes(), b'1.0.0')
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

    def test_direct_uninstall_prunes_verified_historical_copies_and_keeps_changed_ones(self):
        clean = self.saved_rollback('20261201-010101')
        changed = self.saved_rollback('20261202-020202')
        manual = self.saved_rollback('manual')
        (changed / 'Application/manage.py').write_bytes(b'custom')
        self.verify(0, 'uninstall')
        self.assertTrue(clean.exists())
        self.move(self.app, self.replaced)
        self.verify(46, 'uninstall', 'finish')
        self.assertFalse(clean.exists())
        self.assertEqual((changed / 'Application/manage.py').read_bytes(), b'custom')
        self.assertTrue((changed / 'Manifest.json').is_file())
        self.assertTrue((manual / 'Manifest.json').is_file())

    def test_reconnect_refuses_active_or_rollback_folder(self):
        self.verify(45, 'reconnect')
        self.move(self.app, self.previous)
        self.verify(45, 'reconnect')

    def test_reconnect_can_bind_a_renamed_data_folder(self):
        self.move(self.app, self.app.with_name('Offline copy'))
        renamed = self.state.with_name('Relocated portal')
        self.assertEqual(renamed.resolve().parent, self.state.resolve().parent)
        self.state = self.state.rename(renamed)
        self.verify(0, 'reconnect')

    def test_reconnect_refuses_another_active_portals_data(self):
        self.move(self.app, self.app.with_name(PRODUCT + ' - Imported'))
        self.verify(43, 'reconnect')

    def test_uninstall_rejects_hard_link_to_company_file(self):
        (self.app / 'linked').hardlink_to(self.state / 'uploads/file')
        self.verify(41, 'uninstall')
