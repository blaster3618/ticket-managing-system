param([Parameter(Mandatory)][string]$Config)
. "$PSScriptRoot\common.ps1"
$deployment = Get-PortalDeployment
$task = Get-PortalTask $deployment
if ($task.State -ne 'Running') { throw "Portal task is $($task.State). Check Task Scheduler and the supervisor logs." }
Invoke-PortalRelease $deployment.Active check
if ($LASTEXITCODE -eq 75) { exit 75 }
