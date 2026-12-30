"""Rehearse retirement in a private, disposable hosted Linux layout."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import unittest
from unittest import mock

from deploy.layout import prepare_retention as adapter
from deploy.layout import retention
from scripts.tests import test_portal_layout as layout

ACTIVE, OLD, NEW = layout.CURRENT, layout.PREVIOUS, 'c' * 40
CONTROLLER = (
    """
def run():
 if args[0]=='preflight':
  return
 previous=P(verified('previous'))
 source=P(verified('current'))
 dst=target.name
"""
    + adapter.SNAPSHOT
    + """
 try:
  switch()
"""
    + adapter.SUCCESS
    + """
  restore()
"""
    + adapter.END
)


@unittest.skipUnless(os.name == 'posix', 'Hosted Linux')
class HostedRetentionTests(unittest.TestCase):
    def setUp(self):
        self.job = job = layout.PortalLayoutTests()
        self.addCleanup(job.doCleanups)
        job.setUp()
        job.fixture('linux')
        self.root = root = job.host
        for folder in ('ops', 'config', 'staging'):
            (root / folder).mkdir(mode=0o700)
        self.releases = root / 'releases'
        self.assets = root / 'public-static'
        self.old = self.releases / OLD[:7]
        for ref in (OLD, ACTIVE, NEW):
            layout.write(self.assets / ref[:7] / 'portal.css', 'css')
        for ref in (NEW, 'd' * 40):
            shutil.copytree(self.releases / ACTIVE[:7], self.releases / ref[:7])
            receipt = root / 'backups' / ('pre-' + ACTIVE[:7]) / 'release.json'
            info = json.loads(receipt.read_bytes())
            info['commit'] = ref
            layout.write(root / 'backups' / ('pre-' + ref[:7]) / 'release.json', json.dumps(info))
        job.cli('install')
        layout.write(root / 'state/attachments/image', layout.SECRET)
        self.helper = root / 'ops/retention.py'
        self.helper.write_bytes(Path(retention.__file__).read_bytes())
        # Test only processes owned by this disposable fixture, including in unprivileged CI.
        original = Path.glob
        self.enterContext(
            mock.patch.object(Path, 'glob', lambda p, g, **kw: [] if p == Path('/proc') else original(p, g, **kw))
        )

    def switch(self):
        for path in self.root.iterdir():
            if path.is_file():
                path.write_text(path.read_text().replace(ACTIVE[:7], NEW[:7]))
        self.job.cli('refresh')

    def retire(self, verify=None):
        retention.hosted(self.root, self.job.home, OLD, ACTIVE, NEW, verify or (lambda: self.job.cli('check')))

    def test_success_removes_only_displaced_source_and_identical_static(self):
        self.switch()
        before = layout.inventory(self.root)
        self.retire()
        self.job.cli('check')
        self.assertFalse(self.old.exists())
        self.assertFalse((self.assets / OLD[:7]).exists())
        expected = {
            p: h for p, h in before.items() if p.parts[0] not in ('releases', 'public-static') or p.parts[1] != OLD[:7]
        }
        self.assertEqual(expected, layout.inventory(self.root))

    def test_bad_source_assets_and_reference_prevent_retirement(self):
        self.switch()
        for path in (self.old / 'extra', self.assets / OLD[:7] / 'other', self.root / 'ops/other.sh'):
            with self.subTest(path=path):
                layout.write(path, str(self.old))
                with self.assertRaises(ValueError):
                    self.retire()
                self.assertTrue(self.old.exists())
                path.unlink()
        (self.old / 'link').symlink_to(self.root / 'state')
        with self.assertRaises(ValueError):
            self.retire()

    def test_failed_check_after_move_restores_both_directories(self):
        self.switch()
        before = layout.inventory(self.root)

        def verify():
            if not self.old.exists():
                raise RuntimeError('lost approval')

        with self.assertRaises(RuntimeError):
            self.retire(verify)
        self.assertEqual(before, layout.inventory(self.root))
        self.assertEqual([], list((self.root / 'staging').iterdir()))

    def test_write_through_open_file_after_move_restores_source_and_static(self):
        self.switch()
        asset = self.assets / OLD[:7] / 'portal.css'
        expected = layout.inventory(self.root)
        expected[asset.relative_to(self.root)] = hashlib.sha256(b'CSS').hexdigest()
        with asset.open('r+b') as writer:

            def verify():
                if not asset.exists():
                    writer.write(b'CSS')
                    writer.flush()

            with self.assertRaises(ValueError):
                self.retire(verify)
        self.assertEqual(expected, layout.inventory(self.root))
        self.assertEqual([], list((self.root / 'staging').iterdir()))

    def test_collision_or_unchanged_pair_rejected(self):
        for ref in (OLD, OLD[:7] + 'c' * 33, NEW):
            with self.assertRaises(ValueError):
                retention.hosted(self.root, self.job.home, OLD, ACTIVE, ref, lambda: None)
        self.assertTrue(self.old.is_dir())

    def controller(self, action='update'):
        program = adapter.prepare(CONTROLLER, hashlib.sha256(self.helper.read_bytes()).hexdigest())
        self.log = []
        self.restore = mock.Mock()
        namespace = dict(
            __name__='offline',
            BASE=self.root,
            OPS=self.root / 'ops',
            ADMIN=self.job.home,
            target=self.releases / (OLD if action == 'rollback' else NEW)[:7],
            desired=NEW,
            args=[action],
            switch=self.switch,
            restore=self.restore,
            need=retention.require,
            verified=lambda slot: (self.job.home / 'releases' / slot).resolve(),
            sha=retention.digest,
            P=Path,
            json=json,
            note=self.log.append,
        )
        exec(program, namespace)
        return namespace['run']

    def test_generated_hook_runs_after_success_only(self):
        self.controller('preflight')()
        self.assertTrue(self.old.exists())
        self.controller()()
        self.assertFalse(self.old.exists(), self.log)
        self.restore.assert_not_called()

    def test_failed_update_and_rollback(self):
        self.switch = mock.Mock(side_effect=RuntimeError('failed health check'))
        with self.assertRaises(RuntimeError):
            self.controller()()
        self.restore.assert_called_once()
        self.assertTrue(self.old.exists())

        def rollback():
            for path in self.root.iterdir():
                if path.is_file():
                    path.write_text(path.read_text().replace(ACTIVE[:7], OLD[:7]))
            self.job.cli('refresh')

        self.switch = rollback
        self.controller('rollback')()
        self.assertTrue(self.old.exists())
        self.assertEqual(self.log, ['Verified switch to ' + OLD[:7]])

    def test_tampered_helper_never_undoes_healthy_update(self):
        run = self.controller()
        self.helper.write_text('raise SystemExit(1)')
        run()
        self.restore.assert_not_called()
        self.job.cli('check')
        self.assertIn('Review release cleanup', self.log[-1])
        self.assertTrue(self.old.exists())

    def test_only_stage_once_and_reject_unknown_controller(self):
        path = self.root / 'ops/switch.py'
        stage = self.root / 'staging/work'
        path.write_text('unknown')
        with self.assertRaises(ValueError):
            adapter.stage(self.root, stage)
        path.write_text(CONTROLLER)
        adapter.stage(self.root, stage)
        self.assertEqual(path.read_text(), CONTROLLER)
        with self.assertRaises(FileExistsError):
            adapter.stage(self.root, stage)
        with self.assertRaises(ValueError):
            adapter.prepare((stage / 'switch.py').read_text(), 'f' * 64)
