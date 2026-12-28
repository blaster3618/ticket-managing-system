import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from deploy.layout import retire_legacy as tool


class RetirementTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        parent = Path(tmp.name).resolve()
        self.root = parent / 'host'
        self.vault = parent / 'vault'
        self.vault.mkdir(0o700)
        self.releases = self.root / 'releases'
        self.ops = self.root / 'ops'
        self.ops.mkdir(parents=True)
        self.state = self.root / 'config' / 'deployment.json'
        self.state.parent.mkdir()
        self.active, self.previous, self.first, self.second = [letter * 40 for letter in 'abcd']
        self.refs = [self.first, self.second]
        self.state.write_text(
            json.dumps({'Active': str(self.releases / self.active), 'Previous': str(self.releases / self.previous)})
        )
        for ref in [self.active, self.previous, *self.refs]:
            folder = self.releases / ref
            (folder / '.venv').mkdir(parents=True)
            (folder / '.venv' / 'pyvenv.cfg').write_bytes(b'dummy')
            (folder / 'manage.py').write_bytes(ref.encode())
            receipt = {'commit': ref, 'sha256': {'manage.py': hashlib.sha256(ref.encode()).hexdigest()}}
            (self.ops / f'release-{ref}.json').write_text(json.dumps(receipt))

    def invoke(self, action, *refs):
        tool.run(action, self.root, self.vault, refs or self.refs)

    def test_round_trip(self):
        original = self.state.read_bytes()
        command = [sys.executable, '-I', '-B', tool.__file__, 'plan', '--root', self.root, '--vault', self.vault]
        result = subprocess.run(command + ['--commit', self.first], capture_output=True, check=True)
        self.assertIn(b'plan OK', result.stdout)
        self.assertEqual(list(self.vault.iterdir()), [])
        self.invoke('archive')
        self.invoke('verify')
        self.assertEqual({p.name for p in self.releases.iterdir()}, {self.active, self.previous})
        self.invoke('restore')
        self.invoke('verify')
        for ref in self.refs:
            self.assertEqual((self.releases / ref / '.venv' / 'pyvenv.cfg').read_bytes(), b'dummy')
        self.assertEqual(original, self.state.read_bytes())
        self.assertEqual(len(list(self.ops.iterdir())), 4)
        self.invoke('archive')
        self.assertTrue((self.vault / self.second).is_dir())

    def test_protect_selected_and_decline_unknown_paths(self):
        for name in [self.active, self.previous, '../ops', 'A' * 40, self.first]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.invoke('archive', self.first, name)
        for path in [self.root, self.ops, Path('relative')]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                tool.run('archive', self.root, path, self.refs)
        (self.vault / 'unrelated').touch()
        with self.assertRaises(ValueError):
            self.invoke('archive')
        self.assertTrue((self.releases / self.first).exists())

    def test_preflight_all_sources_and_detect_extra_files(self):
        second = self.releases / self.second
        (second / 'extra').touch()
        with self.assertRaises(ValueError):
            self.invoke('archive')
        (second / 'extra').unlink()
        (second / 'manage.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.invoke('archive')
        self.assertEqual(list(self.vault.iterdir()), [])

    def test_no_restore_over_collision_or_changed_environment(self):
        self.invoke('archive')
        with self.assertRaises(ValueError):
            self.invoke('restore', self.first)
        occupied = self.releases / self.second
        occupied.mkdir()
        with self.assertRaises(ValueError):
            self.invoke('restore')
        self.assertTrue(occupied.is_dir())
        occupied.rmdir()
        (self.vault / self.first / '.venv' / 'pyvenv.cfg').write_bytes(b'new data')
        with self.assertRaises(ValueError):
            self.invoke('restore')
        self.assertTrue((self.vault / self.second).is_dir())

    def test_rollback_partial_failure(self):
        original_move = tool.move

        def fail_second(src, dst):
            if src == self.releases / self.second:
                raise OSError('simulated lock')
            original_move(src, dst)

        with patch.object(tool, 'move', side_effect=fail_second), self.assertRaises(OSError):
            self.invoke('archive')
        self.assertTrue(all((self.releases / ref).is_dir() for ref in self.refs))
        self.invoke('archive')
        self.invoke('verify')

    def test_reject_link_inside_environment(self):
        try:
            (self.releases / self.first / '.venv' / 'external').symlink_to(self.ops, target_is_directory=True)
        except OSError:
            self.skipTest('Symbolic link privilege unavailable')
        with self.assertRaises(ValueError):
            self.invoke('archive')
        self.assertEqual(list(self.vault.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
