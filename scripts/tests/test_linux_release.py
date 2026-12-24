"""Exercise Linux release links in a disposable folder with no service or privilege changes."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SOURCE = Path(__file__).resolve().parents[2] / 'deploy/linux/release.sh'
STUBS = r"""
test_service() {
    [ "$2" = ticket-portal.service ] || exit 90
    if [ "$1" = stop ]; then [ -f "$conf/maintenance" ] || exit 91
    else [ ! -e "$conf/maintenance" ] || exit 92; fi
    echo "$1" >> "$base/events"
    if [ "$1" = "$FAIL" ]; then return 1; fi
}
test_release() {
    expected="-u ticket-portal -- .venv/bin/python -B -m deploy.production --config $conf/production.env"
    [ "$1 $2 $3 $4 $5 $6 $7 $8 $9" = "$expected" ] || exit 93
    shift 9
    if [ "$1" = check ]; then [ "$2" = --since ] && [ "$3" -gt 0 ] || exit 94; fi
    echo "${PWD##*/}:$1" >> "$base/events"
    if [ "$1" = "$FAIL" ]; then return "$CODE"; fi
}
"""


@unittest.skipUnless(sys.platform == 'linux', 'Requires Linux symlinks, flock and GNU coreutils')
class LinuxReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.root = Path(temp).resolve()
        self.base = self.root / 'app'
        self.current = self.base / 'current'
        self.guard = self.root / 'conf/maintenance'
        self.guard.parent.mkdir()
        for version in ('v1', 'v2'):
            python = self.base / 'releases' / version / '.venv/bin/python'
            python.parent.mkdir(parents=True)
            python.touch(mode=0o700)
            (self.base / 'releases' / version).chmod(0o755)
        self.base.chmod(0o755)
        (self.base / 'releases').chmod(0o755)
        self.current.symlink_to('releases/v1')
        source = SOURCE.read_text().replace('systemctl ', 'test_service ').replace('runuser ', 'test_release ')
        source = source.replace('/opt/ticket-portal', '"$PWD/app"').replace('/etc/ticket-portal', '"$PWD/conf"')
        source = source.replace('$(id -u)', '0').replace('! -user root', f'! -uid {os.getuid()}')
        for unsafe in ('systemctl', 'runuser', '/opt/', '/etc/'):
            self.assertNotIn(unsafe, source)
        self.script = STUBS + source

    def switch(self, *args, fail='', status=1, expected=0):
        result = subprocess.run(
            ['/bin/sh', '-c', self.script, 'release.sh', *args],
            cwd=self.root,
            env={'FAIL': fail, 'CODE': str(status)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, expected, result.stderr)

    def test_round_trip_and_maintenance(self):
        self.switch('update', 'v2')
        self.assertEqual(self.current.resolve().name, 'v2')
        self.assertEqual(
            (self.base / 'events').read_text().splitlines(),
            ['v2:verify', 'stop', 'v1:backup', 'v2:publish', 'start', 'v2:check'],
        )
        self.switch('rollback', fail='check', status=75, expected=75)
        self.assertEqual(self.current.resolve().name, 'v1')
        self.assertFalse(self.guard.exists())

    def test_reject_invalid_version_and_schema_before_stopping(self):
        self.switch('update', '../v2', expected=1)
        self.switch('update', 'v2', fail='verify', expected=1)
        self.assertEqual((self.base / 'events').read_text().splitlines(), ['v2:verify'])
        self.assertFalse(self.guard.exists())

    def test_backup_failure_leaves_old_release_and_health_failure_allows_recovery(self):
        self.switch('update', 'v2', fail='backup', expected=1)
        self.assertEqual(self.current.resolve().name, 'v1')
        self.assertTrue(self.guard.exists())
        self.switch('update', 'v2', fail='check', expected=1)
        self.assertEqual(self.current.resolve().name, 'v2')
        self.assertTrue(self.guard.exists())
        self.switch('rollback')
        self.assertEqual(self.current.resolve().name, 'v1')
        self.assertFalse(self.guard.exists())
