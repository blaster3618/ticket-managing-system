"""Use a fixture guard. These tests never contact a production host."""

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from deploy.layout.approved_release import approved


class ApprovedReleaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.guard = self.root / 'ops/ReleaseControls-v1/guard.py'
        self.guard.parent.mkdir(parents=True)
        self.guard.write_text(
            "import sys\nassert sys.argv[1:]==['current']\nprint(open('config/deployment.json').read())\n"
        )
        self.digest = hashlib.sha256(self.guard.read_bytes()).hexdigest()
        self.state = self.root / 'config/deployment.json'
        self.state.parent.mkdir()
        self.releases = [self.root / 'releases' / (letter * 40) for letter in 'ab']
        for folder in self.releases:
            exe = folder / '.venv/Scripts/python.exe'
            exe.parent.mkdir(parents=True)
            exe.touch()
        self.select(*self.releases)

    def select(self, a, b):
        self.state.write_text(json.dumps({'Active': str(a), 'Previous': str(b)}))

    def test_switch_and_rollback_follow_approval(self):
        for index in (0, 1, 0):
            self.select(self.releases[index], self.releases[1 - index])
            self.assertEqual(approved(self.root, self.digest), self.releases[index])

    def test_reject_changed_guard_or_approval_failure(self):
        self.guard.write_text('raise SystemExit(9)')
        with self.assertRaises(ValueError):
            approved(self.root, self.digest)
        with self.assertRaises(subprocess.CalledProcessError):
            approved(self.root, hashlib.sha256(self.guard.read_bytes()).hexdigest())

    def test_refuse_unexpected_path(self):
        self.select(self.root / 'other' / ('a' * 40), self.releases[1])
        with self.assertRaises(ValueError):
            approved(self.root, self.digest)

    def test_reject_manifest_race(self):
        with self.guard.open('a') as stream:
            stream.write("open('config/deployment.json','a').write(' ')\n")
        with self.assertRaises(ValueError):
            approved(self.root, hashlib.sha256(self.guard.read_bytes()).hexdigest())
