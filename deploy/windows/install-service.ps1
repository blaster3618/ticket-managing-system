#Requires -RunAsAdministrator
param(
    [Parameter(Mandatory)][string]$Config,
    [Parameter(Mandatory)][PSCredential]$Credential,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9 _.-]{0,99}$')][string]$TaskName = 'Ticket Support System - Production'
)
. "$PSScriptRoot\common.ps1"
$root = (Get-Item -LiteralPath "$PSScriptRoot\..\..").FullName
if ((Test-Path -LiteralPath $manifest) -or (Test-Path -LiteralPath $bootFile)) {
    throw 'Deployment files already exist. Use the update command for an installed portal.'
}
$tasks = Get-ScheduledTask -TaskPath '\'
if ($tasks | Where-Object { $_.TaskName -eq $TaskName }) { throw 'This scheduled task name is already in use.' }
if ($tasks | Where-Object { $_.TaskName -eq 'Ticket Support System - Start at sign-in' -and $_.State -ne 'Disabled' }) {
    Write-Warning 'A sign-in launcher exists. Disable it if it uses the same database or port.'
}
$settings = Invoke-PortalRelease $root describe | ConvertFrom-Json
Invoke-PortalRelease $root verify
$deployment = [PSCustomObject]@{ Config = $Config; Active = $root; Previous = $null; State = $settings.state; TaskName = $TaskName }
$trigger = New-ScheduledTaskTrigger -AtStartup
$options = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
$action = New-ScheduledTaskAction -Execute $shellPath -Argument $bootArgs -WorkingDirectory $privateDir
[IO.File]::Copy((Join-Path $PSScriptRoot 'boot.ps1'), $bootFile, $false)
try {
    Set-PortalDeployment $deployment
    Register-ScheduledTask -TaskPath '\' -TaskName $TaskName -Trigger $trigger -Action $action `
        -Settings $options -User $Credential.UserName -Password $Credential.GetNetworkCredential().Password `
        -RunLevel Limited -Description 'Run the HTTPS portal and workers at system startup, independent of sign-in.' | Out-Null
} catch {
    Remove-Item -LiteralPath $manifest,$bootFile -ErrorAction SilentlyContinue
    throw
}
Write-Host "Installed '$TaskName' as a non-interactive startup task. Run start-production.ps1 to start now."
