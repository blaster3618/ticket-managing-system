param([Parameter(Mandatory)][string]$Config)
. "$PSScriptRoot\common.ps1"
$lock = [IO.File]::Open((Join-Path $privateDir 'update.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try { Start-PortalTask (Get-PortalDeployment) } finally { $lock.Dispose() }
