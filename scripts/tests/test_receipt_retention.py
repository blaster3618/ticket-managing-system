"""Exercise startup, update and rollback on a disposable single-release Linux host."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from deploy.layout import receipt_retention as hook
from scripts.tests.test_portal_layout import inventory, write

FIRST, SECOND, THIRD = [c * 40 for c in 'abc']


@unittest.skipUnless(sys.platform.startswith('linux'), 'Hosted Linux')
class ReceiptRetentionTests(unittest.TestCase):
    def setUp(self):
        root = self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.ops = root / 'ops'
        self.releases = root / 'releases'
        self.private = self.ops / 'retention-v1'
        self.launcher = self.ops / 'start-services.sh'
        self.stage = self.ops / 'candidate'
        self.slot_file = self.private / 'slots.json'
        self.processes = self.enterContext(mock.patch.object(hook, 'check_processes'))
        self.references = self.enterContext(mock.patch.object(hook.rules, 'linux_references'))
        python = root / 'venv-shared/bin/python'
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        write(root / 'state/portal/attachments/file', 'keep')
        write(root / 'state/portal/backups/file', 'keep')
        write(self.ops / 'start-web.py', '')
        write(
            self.launcher,
            f'#!/bin/sh\nset -eu\ncd {root}\numask 077\nexec 8>state/start-web.lock\nflock 8\n'
            f'{root}/ops/manage-release.sh migrate --check\n{python} {root}/ops/start-web.py\n'
            f'exec {python} {root}/ops/start-mail.py\n',
        )
        self.select(FIRST)
        hook.stage(root, self.stage)
        (self.stage / 'retention-v1').rename(self.private)
        (self.stage / 'start-services.sh').replace(self.launcher)

    def select(self, ref):
        folder = self.releases / ref[:7]
        write(folder / 'manage.py', ref)
        files = {key.as_posix(): value for key, value in inventory(folder).items()}
        write(self.root / 'config/release.json', json.dumps({'commit': ref, 'files': files}))
        for name in ('config/portal.env', 'ops/manage-release.sh', 'ops/run-web.sh', 'ops/run-mail.sh'):
            write(self.root / name, f'#!/bin/sh\ncd {folder}\n')
        (self.ops / 'manage-release.sh').chmod(0o700)
        write(self.ops / 'start-mail.py', f'# {folder}\n')

    def update(self, old, new):
        self.select(new)
        return hook.finish(self.root, 'update', old, new)

    def test_first_and_second_updates_protect_unrelated_files(self):
        self.assertEqual(self.update(FIRST, SECOND), 'Recorded both releases')
        self.assertEqual(len(list(self.releases.iterdir())), 2)
        write(self.releases / 'unrelated/file', 'keep')
        self.assertEqual(self.update(SECOND, THIRD), 'Retired aaaaaaa')
        self.assertEqual({p.name for p in self.releases.iterdir()}, {SECOND[:7], THIRD[:7], 'unrelated'})
        self.assertEqual(len(list((self.root / 'state/portal').rglob('file'))), 2)
        self.references.assert_called_once_with(self.root, (self.releases / FIRST[:7],))

    def test_rollback_swaps_the_pair_and_rejects_replay(self):
        self.update(FIRST, SECOND)
        self.select(FIRST)
        with self.assertRaises(ValueError):
            hook.finish(self.root, 'update', SECOND, FIRST)
        hook.finish(self.root, 'rollback', SECOND, FIRST)
        with self.assertRaises(ValueError):
            hook.finish(self.root, 'rollback', SECOND, FIRST)
        self.references.assert_not_called()
        self.assertEqual(len(list(self.releases.iterdir())), 2)
        self.assertEqual(self.update(FIRST, THIRD), 'Retired bbbbbbb')

    def test_wrong_process_or_launcher_never_accepts_a_switch(self):
        self.select(SECOND)
        prior = self.slot_file.read_bytes()
        self.processes.side_effect = ValueError('Wrong PID')
        with self.assertRaises(ValueError):
            hook.finish(self.root, 'update', FIRST, SECOND)
        self.processes.side_effect = None
        write(self.ops / 'run-web.sh', 'cd releases/aaaaaaa')
        with self.assertRaises(ValueError):
            hook.finish(self.root, 'update', FIRST, SECOND)
        self.assertEqual(prior, self.slot_file.read_bytes())

    def test_unknown_files_survive_and_never_retrigger_on_replay(self):
        self.update(FIRST, SECOND)
        file = self.releases / FIRST[:7] / 'unknown'
        write(file, 'keep')
        with self.assertRaises(ValueError):
            self.update(SECOND, THIRD)
        self.assertTrue(file.exists())
        with self.assertRaises(ValueError):
            hook.finish(self.root, 'update', SECOND, THIRD)
        self.assertEqual(len(list(self.releases.iterdir())), 3)

    def test_file_added_during_reference_check_is_preserved(self):
        self.update(FIRST, SECOND)
        source = self.releases / FIRST[:7]
        self.references.side_effect = lambda root, folders: write(source / 'late', 'keep')
        with self.assertRaises(ValueError):
            self.update(SECOND, THIRD)
        self.assertEqual((source / 'late').read_text(), 'keep')
        self.assertEqual((source / 'manage.py').read_text(), FIRST)
        slots = json.loads(self.slot_file.read_bytes())
        self.assertEqual((slots['current']['commit'], slots['previous']['commit']), (THIRD, SECOND))
        self.assertFalse(list(self.private.glob('retiring-*')))

    def test_launcher_requires_success_and_a_deliberate_switch(self):
        self.update(FIRST, SECOND)
        self.select(THIRD)
        before = self.slot_file.read_bytes()
        command = [self.launcher, 'update', SECOND, THIRD]
        subprocess.run([self.launcher], check=True, capture_output=True)
        with (self.ops / 'start-mail.py').open('a') as stream:
            stream.write('raise SystemExit(42)')
        self.assertEqual(subprocess.run(command, capture_output=True).returncode, 42)
        self.select(THIRD)
        write(self.private / 'retention.py', 'raise SystemExit(1)')
        result = subprocess.run(command, check=True, capture_output=True)
        self.assertIn(b'changed retention tools', result.stderr)
        self.assertEqual(before, self.slot_file.read_bytes())
        self.assertEqual(len(list(self.releases.iterdir())), 3)

    def test_unrecognized_launcher_or_extra_release_prevents_staging(self):
        with self.assertRaises(ValueError):
            hook.stage(self.root, self.ops / 'again')
        self.select(SECOND)
        with self.assertRaises(ValueError):
            hook.stage(self.root, self.ops / 'again')
        self.assertFalse((self.ops / 'again').exists())
