"""Exercise the Windows post-update job against disposable installations and approval records."""

import json
import subprocess
import unittest
from unittest.mock import patch

from deploy.layout import retention
from scripts.tests import test_portal_layout as layout
from scripts.tests import test_sync_windows as sync_tests
from scripts.tests.test_sync_windows import digest


ACTIVE, OLD = layout.CURRENT, layout.PREVIOUS
NEW, STAGED = 'c' * 40, 'd' * 40


class WindowsRetentionTests(unittest.TestCase):
    def setUp(self):
        job = self.job = sync_tests.WindowsSyncTests()
        self.addCleanup(job.doCleanups)
        job.setUp()
        self.root = job.root
        self.releases = self.root / 'releases'
        self.controls = job.guard.parent
        self.change = self.controls / ('change-' + 'e' * 32)
        self.helper = self.root / 'ops/StandardLayout-v1/retention.py'
        self.helper.parent.mkdir(mode=0o700)
        self.helper.write_bytes(layout.TOOL.with_name('retention.py').read_bytes())
        job.args.extend(['--retention-sha256', digest(self.helper)])
        self.proofs = {commit: self.release(commit) for commit in (ACTIVE, OLD, NEW, STAGED)}
        for name in ('backups/database.bak', 'attachments/private.txt', 'logs/mail.log', 'staticfiles/site.css'):
            layout.write(self.root / 'data' / name, layout.SECRET)

    def release(self, commit):
        folder = self.releases / commit
        layout.write(folder / 'manage.py', '# checkout ' + commit)
        layout.write(folder / 'requirements.txt', '')
        layout.write(folder / 'app/views.py', '# portal')
        layout.write(folder / '.venv/Scripts/python.exe', 'fixture')
        layout.write(folder / '.venv/Lib/site-packages/dependency.py', '# runtime')
        files = {p.as_posix(): sha for p, sha in layout.inventory(folder).items() if p.parts[0] != '.venv'}
        source = self.root / 'ops' / f'release-{commit}.json'
        tested = self.root / 'ops' / f'tested-{commit}.json'
        layout.write(source, json.dumps({'commit': commit, 'sha256': files}))
        layout.write(tested, json.dumps({'commit': commit, 'source': digest(source)}))
        return [digest(source), digest(tested)]

    def transition(self, target=NEW):
        self.change.mkdir()
        before, after = self.change / 'before.json', self.change / 'after.json'
        before.write_bytes(self.job.manifest.read_bytes())
        self.job.host.set_active(target, ACTIVE)
        after.write_bytes(self.job.manifest.read_bytes())
        (self.root / 'approved').write_bytes(after.read_bytes())
        self.approval = self.controls / 'approved' / f'{digest(before)}.json'
        layout.write(self.approval, json.dumps({'Active': self.proofs[ACTIVE], 'Previous': self.proofs[OLD]}))
        assets = self.change / 'assets.json'
        layout.write(assets, json.dumps({'before': digest(before), 'after': digest(after)}))
        layout.write(self.change / 'complete', digest(assets))

    def assert_preserved(self):
        """Retention can report a warning or fail, but the new links must work independently."""
        before = layout.inventory(self.root)
        result = subprocess.run(self.job.args, capture_output=True, text=True, cwd=self.job.host.tmp, timeout=60)
        self.assertNotIn(layout.SECRET, result.stdout + result.stderr)
        self.job.host.cli('check')
        self.assertEqual(before, layout.inventory(self.root))

    def test_update_removes_only_superseded_copy_and_repeated_run_is_idle(self):
        self.transition()
        before = layout.inventory(self.root)
        self.job.tick()
        self.job.host.cli('check')
        self.assertFalse((self.releases / OLD).exists())
        expected = {p: sha for p, sha in before.items() if p.parts[:2] != ('releases', OLD)}
        self.assertEqual(expected, layout.inventory(self.root))
        self.job.tick()
        self.assertEqual(expected, layout.inventory(self.root))

    def test_pending_and_failed_approval_defer_cleanup_until_verified(self):
        self.transition()
        pending = self.change / 'pending'
        complete = self.change / 'complete'
        complete.rename(pending)
        before = layout.inventory(self.releases)
        self.assertEqual(self.job.tick(), 'Deferred during maintenance')
        pending.rename(complete)
        (self.root / 'approved').unlink()
        self.job.tick(False)
        self.assertEqual(before, layout.inventory(self.releases))
        self.assertEqual((self.job.admin / 'releases/current').resolve(), self.releases / ACTIVE)
        (self.root / 'approved').write_bytes(self.job.manifest.read_bytes())
        self.job.tick()
        self.job.host.cli('check')
        self.assertFalse((self.releases / OLD).exists())

    def test_rollback_and_idle_ticks_never_prune(self):
        self.transition(OLD)
        before = layout.inventory(self.root)
        self.job.tick()
        self.job.host.cli('check')
        self.job.tick()
        self.assertEqual(before, layout.inventory(self.root))

    def test_aborted_change_preserves_every_copy(self):
        self.transition()
        (self.change / 'complete').rename(self.change / 'aborted')
        self.assert_preserved()

    def test_modified_completion_record_is_rejected(self):
        self.transition()
        layout.write(self.change / 'assets.json', '{}')
        self.assert_preserved()

    def test_completion_must_cover_both_manifest_hashes(self):
        self.transition()
        assets = self.change / 'assets.json'
        valid = json.loads(assets.read_bytes())
        for key in ('before', 'after'):
            with self.subTest(key=key):
                layout.write(assets, json.dumps({**valid, key: '0' * 64}))
                layout.write(self.change / 'complete', digest(assets))
                with self.assertRaises(ValueError):
                    retention.completed(
                        self.controls, self.job.manifest.read_bytes(), self.releases / ACTIVE, self.releases / OLD
                    )

    def test_late_runtime_change_restores_displaced_release(self):
        self.transition()
        self.job.host.cli('refresh')
        old = self.releases / OLD
        dependency = old / '.venv/Lib/site-packages/dependency.py'
        former = {'previous': OLD, 'current': ACTIVE}

        def change_runtime(path):
            self.assertEqual(path, old)
            dependency.write_bytes(b'# changed')

        with patch.object(retention, 'windows_references', change_runtime), self.assertRaises(ValueError):
            retention.windows(self.root, self.job.admin, former, self.job.manifest.read_bytes(), lambda: None)
        self.assertEqual(dependency.read_bytes(), b'# changed')
        self.assertTrue((old / 'manage.py').is_file())
        self.job.host.cli('check')

    def test_removal_never_sweeps_up_new_files(self):
        folder = self.root / 'staging'
        layout.write(folder / 'verified', 'original')
        snapshot = retention.inventory(folder)
        layout.write(folder / 'late', 'keep')
        with self.assertRaises(OSError):
            retention.remove_verified(folder, snapshot)
        self.assertEqual((folder / 'late').read_text(), 'keep')

    def test_removal_rechecks_each_file_before_unlinking(self):
        folder = self.root / 'staging'
        layout.write(folder / 'verified', 'original')
        snapshot = retention.inventory(folder)
        layout.write(folder / 'verified', 'modified')
        with self.assertRaises(ValueError):
            retention.remove_verified(folder, snapshot)
        self.assertEqual((folder / 'verified').read_text(), 'modified')

    def test_missing_prior_approval_preserves_every_copy(self):
        self.transition()
        self.approval.unlink()
        self.assert_preserved()

    def test_tested_receipt_must_match_approved_bytes(self):
        self.transition()
        tested = self.root / 'ops' / f'tested-{OLD}.json'
        record = json.loads(tested.read_bytes())
        layout.write(tested, json.dumps(record, indent=2))
        self.assert_preserved()

    def test_modified_superseded_source_is_preserved(self):
        self.transition()
        layout.write(self.releases / OLD / 'app/views.py', layout.SECRET)
        self.assert_preserved()

    def test_redirected_runtime_is_preserved(self):
        self.transition()
        link = self.releases / OLD / '.venv/external'
        link.symlink_to(self.root / 'data', target_is_directory=True)
        self.assert_preserved()
        self.assertTrue(link.is_symlink())


if __name__ == '__main__':
    unittest.main()
