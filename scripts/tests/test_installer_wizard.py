"""Exercise retained-data inspection and process ownership using only disposable fixtures."""

import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SRC = Path(__file__).resolve().parents[2] / 'deploy/windows/installer/src'
PRODUCT = 'Ticket Support System'


@unittest.skipUnless(sys.platform == 'win32', 'Native Windows file attributes and process records.')
class InstallerWizardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, 'path', sys.path.copy()), patch.dict(sys.modules):
            for name in ('provision', 'import_portal'):
                sys.modules.pop(name, None)
            cls.checks = runpy.run_path(str(SRC / 'maintenance_check.py'))

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state = self.root / 'Relocated portal data'
        self.archives = self.state / 'Backups/maintenance'
        self.archives.mkdir(parents=True)
        self.uninstall = self.archives / 'uninstall-20261101T023400Z-1234567890abcdef.age'
        self.uninstall.write_bytes(b'age-encryption.org/v1\nfixture')
        package = self.root / 'Program Files' / (PRODUCT + ' - Maintenance')
        self.enterContext(patch.object(self.checks['p'], 'ROOT', package))

    def test_relocated_data_needs_a_dated_uninstall_archive_and_matching_target(self):
        verify = self.checks['retained_installation']
        verify(self.state, self.archives, False)
        with self.assertRaises(ValueError):
            verify(self.root / (PRODUCT + ' - Imported'), self.archives, False)
        self.uninstall.write_bytes(b'unrecognized')
        with self.assertRaises(ValueError):
            verify(self.state, self.archives, False)

    def test_confirmation_uses_verified_counts_and_latest_completed_backup_and_defaults_to_no(self):
        confirm = self.checks['confirm_reconnection']
        tables = {'accounts_entity': {'count': 11}, 'accounts_company': {'count': 2}, 'tickets_ticket': {'count': 1200}}
        self.assertEqual(self.checks['last_backup'](self.state), '2026-11-01 02:34 UTC')
        weekly = self.state / 'Backups/weekly/0123456789abcdef/weekly-2026-11-17_093015000000Z.age'
        weekly.parent.mkdir(parents=True)
        weekly.write_bytes(self.uninstall.read_bytes())
        self.assertEqual(self.checks['last_backup'](self.state), '2026-11-01 02:34 UTC')
        weekly.with_suffix('.json').write_text('{}')
        (self.archives / 'repair-20261217T030000Z-1234567890abcdef.age').write_bytes(b'partial')
        ask = Mock(return_value=7)
        api = SimpleNamespace(windll=SimpleNamespace(user32=SimpleNamespace(MessageBoxW=ask)))
        with patch.dict(confirm.__globals__, ctypes=api):
            with self.assertRaises(SystemExit) as cancelled:
                confirm(self.state, tables)
            self.assertEqual(cancelled.exception.code, 57)
            _, body, _, flags = ask.call_args.args
            self.assertIn(str(self.state / 'Database'), body)
            self.assertIn('11', body)
            self.assertIn('1,200', body)
            self.assertIn('2026-11-17 09:30 UTC', body)
            self.assertTrue(flags & 0x100)
            ask.return_value = 6
            confirm(self.state, tables)
        self.assertEqual(ask.call_count, 2)

    def test_stop_only_matches_the_verified_launcher_and_database(self):
        # Evaluate the selectors and an isolated request file. No real process control or pg_ctl.
        powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        subprocess.run(
            [powershell, '-NoProfile', '-NonInteractive', '-Command', STOP_FIXTURES],
            check=True,
            timeout=30,
            cwd=self.root,
            env={**os.environ, 'TEST_HELPER': str(SRC / 'stop-portal.ps1')},
        )


STOP_FIXTURES = r'''
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
$tree = [Management.Automation.Language.Parser]::ParseFile($env:TEST_HELPER,[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw $errors[0] }
foreach ($node in $tree.EndBlock.Statements) {
    if ($node -is [Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -in @('Get-PortalLaunchers','Get-PortalDatabase','Get-PortalActivity',
                        'Assert-PortalPath','Request-BootStop')) {
        . ([scriptblock]::Create($node.Extent.Text))
    }
}
$root = 'C:\Program Files\Ticket Support System'
$python = "$root\Runtime\Python\python.exe"
$shell = "$PSHOME\powershell.exe"
$launch = '"' + $shell + '" -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' +
    "$root\Launchers\start-local.ps1" + '" -Port 8080 '
$runtime = '"' + $python + '" -B -u "' + "$root\Application\scripts\local_runtime.py" +
    '" --runtime "' + "$root\Runtime" + '" --port 8080 --parent-pid 23'
$parent = [pscustomobject]@{ProcessId=23;CreationDate=1;ExecutablePath=$shell;CommandLine=$launch}
$child = [pscustomobject]@{ProcessId=27;ParentProcessId=23;CreationDate=2;ExecutablePath=$python;CommandLine=$runtime}
$review = [pscustomobject]@{ProcessId=29;ExecutablePath=$python;CommandLine='python -B C:\Review\manage.py runserver'}
$records = @($parent,$child,$review)
$found = @(Get-PortalLaunchers $records $root)
if ($found.Count -ne 1 -or $found[0].Launcher.ProcessId -ne 23) { throw 'Wrong launcher' }
if ((Get-PortalActivity $records $root $found) -ne 0) { throw 'Blocked verified shutdown' }
if ((Get-PortalActivity @($review) $root @()) -ne 0) { throw 'Other portal interfered' }
if ((Get-PortalActivity $records $root @()) -ne 62) { throw 'Unaccounted process ignored' }
if (@(Get-PortalLaunchers $records "$root - Imported").Count) { throw 'Other installation matched' }
$parent.CommandLine = $launch.Replace(' -Port 8080 ', '')
$child.CommandLine = $runtime + ' --lan 192.168.1.50'
if (@(Get-PortalLaunchers $records $root).Count -ne 1) { throw 'Boot launcher with a LAN address missed' }
$child.CommandLine += ' --other'
if (@(Get-PortalLaunchers $records $root).Count) { throw 'Extra LAN arguments accepted' }
$child.CommandLine = $runtime
$parent.CommandLine = $launch
$parent.CreationDate = 3
try { Get-PortalLaunchers $records $root } catch { $rejected = $true }
if (!$rejected) { throw 'Reused PID accepted' }
$child.CommandLine = $runtime + ' --other'
if (@(Get-PortalLaunchers $records $root).Count) { throw 'Unexpected command accepted' }
if ((Get-PortalActivity @($child) $root @()) -ne 62) { throw 'Unknown supervisor ignored' }
$child.CommandLine = "$root\Application\scripts\weekly_backup.py"
if ((Get-PortalActivity @($child) $root @()) -ne 61) { throw 'Active backup ignored' }
$cluster = Join-Path (Get-Location).Path 'Database'
[void][IO.Directory]::CreateDirectory($cluster)
$bin = "$root\Runtime\PostgreSQL\bin"
$pg = [pscustomobject]@{
    ProcessId=83;ExecutablePath="$bin\postgres.exe";CommandLine='postgres.exe -D "' + $cluster + '"'
}
[IO.File]::WriteAllLines("$cluster\postmaster.pid",@('83',$cluster,'0','5427'))
if ((Get-PortalDatabase @($pg) $cluster $bin).ProcessId -ne 83) { throw 'Expected database not matched' }
$pg.CommandLine = 'postgres.exe -D "' + $cluster + ' old"'
$rejected = $false
try { Get-PortalDatabase @($pg) $cluster $bin } catch { $rejected = $true }
if (!$rejected) { throw 'Other database matched' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$owner = $identity.User.Value
$image = "$bin\postgres.exe"
function Get-PortalImagePath([int]$ProcessId) { if ($ProcessId -ne 83) { throw 'Wrong PID' }; $image }
function Invoke-CimMethod($InputObject,$MethodName) { [pscustomobject]@{Sid=$owner} }
function Get-CimInstance($ClassName,$Filter) { return $null }
$date = [DateTimeOffset]::FromUnixTimeSeconds(1800000000).LocalDateTime
$boot = [pscustomobject]@{
    ProcessId=83; ExecutablePath=$null; CommandLine=$null; CreationDate=$date; SessionId=0; Name='postgres.exe'
}
$pidFile = "$cluster\postmaster.pid"
[IO.File]::WriteAllLines($pidFile,@('83',$cluster,'1800000000','5427'))
function Assert-BootRejected {
    try { $null=Get-PortalDatabase @($boot) $cluster $bin -AllowBoot } catch { return }
    throw 'Invalid boot database accepted'
}
$boot.SessionId=1
Assert-BootRejected
$boot.SessionId=0
$boot.CreationDate=$date.AddHours(1)
Assert-BootRejected
$boot.CreationDate=$date
$owner='S-1-0-0'
Assert-BootRejected
$owner=$identity.User.Value
$image="$bin\other.exe"
Assert-BootRejected
$image="$bin\postgres.exe"
$boot.CommandLine='postgres.exe -D "C:\Other"'
Assert-BootRejected
$boot.CommandLine=$null
[IO.File]::WriteAllLines($pidFile,@('83',$cluster,'1800000000\bad','5427'))
Assert-BootRejected
[IO.File]::WriteAllLines($pidFile,@('83',$cluster,'1800000000','5427'))
$rejected=$false
try { Get-PortalDatabase @($boot) $cluster $bin } catch { $rejected=$true }
if (!$rejected) { throw 'Ordinary stop accepted a boot process' }
$database=Get-PortalDatabase @($boot) $cluster $bin -AllowBoot
if ($database.BootEpoch -ne '1800000000') { throw 'Expected verified boot database' }
$logs = Join-Path (Get-Location).Path 'Logs'
[void][IO.Directory]::CreateDirectory($logs)
$request = "$logs\stop-boot-83-1800000000.request"
[IO.File]::WriteAllText($request,'existing')
$rejected=$false
try { Request-BootStop $database $cluster } catch { $rejected=$true }
if (!$rejected -or [IO.File]::ReadAllText($request) -ne 'existing') { throw 'Clobbered existing request' }
[IO.File]::Delete($request)
function Start-Sleep($Milliseconds) {
    if (![IO.File]::Exists($request)) { throw 'Missing request' }
    [IO.File]::Delete($pidFile)
}
if ((Request-BootStop $database $cluster) -ne 0 -or (Get-Item -LiteralPath $request).Length -ne 0) {
    throw 'Wrong boot stop request'
}

'''
