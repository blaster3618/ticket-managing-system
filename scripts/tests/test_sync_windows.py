"""Run the scheduled synchronizer with offline releases and an isolated approval stub."""

import hashlib
import os
import subprocess
import sys
import unittest

from deploy.layout import sync_windows
from scripts.tests import test_portal_layout as layout


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest().upper()


class WindowsSyncTests(unittest.TestCase):
    def setUp(self):
        host = self.host = layout.PortalLayoutTests()
        self.addCleanup(host.doCleanups)
        host.setUp()
        host.fixture()
        host.cli('install')
        self.root = host.host
        self.admin = host.home
        self.manifest = self.root / 'config/deployment.json'
        self.tool = self.admin / 'portal.py'
        self.guard = self.root / 'ops/ReleaseControls-v1/guard.py'
        self.locks = (self.root / 'ops/control.lock', self.root / 'config/update.lock')
        for path in self.locks:
            path.touch()
        layout.write(
            self.guard,
            'from pathlib import Path\nimport sys\n'
            'assert sys.argv[1:] == ["saved", str(Path.cwd() / "config/deployment.json")]\n'
            'assert Path(sys.argv[2]).read_bytes() == Path("approved").read_bytes()\n',
        )
        self.args = [
            sys.executable,
            '-I',
            '-B',
            '-S',
            sync_windows.__file__,
            '--root',
            self.root,
            '--admin',
            self.admin,
            '--portal-sha256',
            digest(self.tool),
            '--guard-sha256',
            digest(self.guard),
        ]

    def swap(self, rollback=False):
        a, b = layout.CURRENT, layout.PREVIOUS
        self.host.set_active(*((a, b) if rollback else (b, a)))
        (self.root / 'approved').write_bytes(self.manifest.read_bytes())

    def tick(self, success=True):
        result = subprocess.run(self.args, capture_output=True, text=True, cwd=self.host.tmp, timeout=30)
        self.assertNotIn(layout.SECRET, result.stdout + result.stderr)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout.strip()

    def test_idle_switch_and_rollback(self):
        # No approval stub input exists on the first tick. The unchanged path must be inexpensive.
        self.assertEqual(self.tick(), 'Already current')
        for rollback in (False, True):
            self.swap(rollback)
            before = layout.inventory(self.root)
            self.assertEqual(self.tick(), 'Refreshed and verified')
            self.assertEqual(before, layout.inventory(self.root))
            self.host.cli('check')
            self.assertEqual(self.tick(), 'Already current')

    def test_both_locks_and_maintenance_markers_defer_then_retry(self):
        self.swap()
        for path in self.locks:
            with self.subTest(lock=path.name), sync_windows.exclusive(path):
                self.assertEqual(self.tick(), 'Deferred while busy')
        for marker in (
            self.root / 'data/stop.request',
            self.guard.parent / 'change-abc/pending',
            self.root / 'data/STOP.REQUEST',
            self.guard.parent / 'Change-xyz/Pending',
        ):
            layout.write(marker, '')
            self.assertEqual(self.tick(), 'Deferred during maintenance')
            marker.unlink()
        self.assertEqual((self.admin / 'releases/current').resolve().name, layout.CURRENT)
        self.assertEqual(self.tick(), 'Refreshed and verified')

    def test_reject_failed_approval_or_changed_manifest(self):
        self.swap()
        (self.root / 'approved').unlink()
        self.tick(False)
        layout.write(self.guard, 'from pathlib import Path\nPath("config/deployment.json").write_text("{}")\n')
        self.args[-1] = digest(self.guard)
        self.tick(False)
        self.assertEqual((self.admin / 'releases/current').resolve().name, layout.CURRENT)

    def test_reject_changed_tools_and_release_inventory(self):
        self.swap()
        for path in self.guard, self.tool, self.root / 'releases' / layout.PREVIOUS / 'manage.py':
            original = path.read_bytes()
            path.write_bytes(original + b'\n')
            self.tick(False)
            path.write_bytes(original)
        self.assertEqual((self.admin / 'releases/current').resolve().name, layout.CURRENT)

    def test_reject_wrong_root_or_repointed_link(self):
        saved = (self.admin / 'layout.json').read_bytes()
        (self.admin / 'layout.json').write_bytes(saved.replace(b'private host', b'other folder'))
        self.tick(False)
        (self.admin / 'layout.json').write_bytes(saved)
        link = self.admin / 'runtime/current'
        link.unlink()
        link.symlink_to(self.root, target_is_directory=True)
        self.tick(False)
        self.swap()
        self.tick(False)
        self.assertEqual(link.resolve(), self.root)

    def test_refuse_redirected_root_and_hard_linked_guard(self):
        self.swap()
        alias = self.host.tmp / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        self.args[self.args.index('--root') + 1] = alias
        self.tick(False)
        self.args[self.args.index('--root') + 1] = self.root
        os.link(self.guard, self.root / 'copy')
        self.tick(False)
        self.assertEqual((self.admin / 'releases/current').resolve().name, layout.CURRENT)


if __name__ == '__main__':
    unittest.main()
