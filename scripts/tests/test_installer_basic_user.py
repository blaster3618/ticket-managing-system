"""Exercise the actual Windows privilege boundary without running Setup or starting a service."""

import os
from pathlib import Path
import re
import subprocess
from unittest.mock import patch
import sys
from tempfile import TemporaryDirectory
import unittest

SRC = Path(__file__).resolve().parents[2] / 'deploy/windows/installer/src'
SETUP = (SRC / 'setup.iss').read_text(encoding='utf8')
HELPER = SRC / 'basic-user.ps1'


def original_user_probe():
    block = SETUP.split('Probe := ', 1)[1].split('if not ExecAsOriginalUser(', 1)[0]
    return ''.join(word.replace("''", "'") for word in re.findall(r"'((?:[^']|'')*)'", block))


class UserBoundaryTests(unittest.TestCase):
    def test_all_user_operations_share_the_limited_launcher(self):
        self.assertIn('PrivilegesRequired=admin\n', SETUP)
        self.assertEqual(SETUP.count('ExecAsOriginalUser('), 2)
        self.assertEqual(SETUP.count('ExecPortalUser('), 7)  # definition and six call sites
        maintenance = (SRC / 'maintenance.iss').read_text(encoding='utf8')
        self.assertNotIn('ExecAsOriginalUser(', maintenance)
        self.assertIn("ExecPortalUser(P,Args,Base + '\\Application',Code)", maintenance)
        self.assertIn('runasoriginaluser', SETUP)
        for name in ('configure.ps1', 'maintenance_links.ps1', 'stop-portal.ps1'):
            self.assertIn('::Administrator)) { exit 20 }', (SRC / name).read_text(encoding='utf8'))
        self.assertIn('require(not ctypes.windll.shell32.IsUserAnAdmin())', (SRC / 'maintenance_check.py').read_text())
        launcher = (SRC / 'open.ps1').read_text()
        self.assertLess(launcher.index('basic-user.ps1'), launcher.index('native-state.ps1'))
        self.assertIn('$LimitedChild -or $VerifyPid', launcher)
        self.assertIn('if ($Background) { $launch +=', launcher)

    def test_only_builtin_administrator_selects_special_handling(self):
        probe = original_user_probe()
        sid_pattern = re.search(r"-match '([^']+)'", probe)[1].replace(r'\z', r'\Z')
        self.assertIn('exit 10', probe)
        self.assertIn('{exit 11}; exit 20', probe)
        self.assertIn(sid_pattern.replace(r'\Z', r'\z'), (SRC / 'open.ps1').read_text())
        self.assertRegex('S-1-5-21-100-200-300-500', sid_pattern)
        for sid in ('S-1-5-18', 'S-1-5-32-544', 'S-1-5-21-100-200-300-1500', 'S-1-5-21-100-200-300-501'):
            self.assertNotRegex(sid, sid_pattern)

    @unittest.skipUnless(sys.platform == 'win32', 'Requires Windows Basic User and Windows PowerShell.')
    def test_windows_privilege_drop_and_exact_child_status(self):
        shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'

        def run(args, cwd=SRC):
            return subprocess.run(f'"{shell}" {args}', executable=str(shell), cwd=cwd, timeout=60).returncode

        mode = run(original_user_probe())
        self.assertIn(mode, (10, 11, 20))
        prefix = f'-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "{HELPER}"'
        self.assertEqual(run(prefix + ' -Image "untrusted.exe" -Parameters " test"'), 25)
        if mode == 10:
            self.assertEqual(run(prefix + f' -Image "{shell}" -Parameters " -NoProfile -Command exit 93"'), 25)
            return

        def limited(args, cwd):
            # Match the nested Windows command line that Inno sends via ExecAsOriginalUser.
            escaped = args.replace('"', r'\"')
            return run(prefix + f' -Image "{shell}" -Parameters " {escaped}"', cwd)

        with TemporaryDirectory(prefix='Portal limited user ') as directory:
            path = Path(directory) / 'read user.ps1'
            path.write_text(CHILD, encoding='ascii')
            self.assertEqual(limited(original_user_probe(), directory), 10)
            probe = '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File'

            identity = subprocess.check_output(
                [str(shell), '-NoProfile', '-NonInteractive', '-Command', IDENTITY], text=True, timeout=30
            ).strip()
            with patch.dict(os.environ, TEST_EXPECTED_USER=identity):
                self.assertEqual(limited(f'{probe} "{path}" -Example "A & B"', directory), 73)


IDENTITY = "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value + ':' + (Get-Process -Id $PID).SessionId"
CHILD = r"""
param([string]$Example)
$ErrorActionPreference = 'Stop'
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($id)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    exit 70
}
if (($id.User.Value + ':' + (Get-Process -Id $PID).SessionId) -ne $env:TEST_EXPECTED_USER) { exit 74 }
if ($Example -cne 'A & B' -or [Environment]::CurrentDirectory -ne $PSScriptRoot) { exit 71 }
if (!(whoami.exe /groups /fo csv /nh | Select-String -SimpleMatch 'S-1-16-8192')) { exit 72 }
exit 73
"""
