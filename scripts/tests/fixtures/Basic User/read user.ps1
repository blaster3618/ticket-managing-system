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
