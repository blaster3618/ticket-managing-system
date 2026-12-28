param(
    [switch]$Lan,
    [ValidateRange(1,65535)][int]$Port = 8080
)
$ErrorActionPreference = 'Stop'
$name = 'Ticket Support System - Start at sign-in'
if (Get-ScheduledTask | Where-Object { $_.TaskPath -eq '\' -and $_.TaskName -eq $name }) {
    throw "Scheduled task '$name' already exists. Review it in Task Scheduler before changing this installation."
}

$root = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $root 'launchers\start-local.ps1'
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$options = @('-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'RemoteSigned')
$portal = @('-Port', "$Port")
if ($Lan) { $portal += '-Lan' }

& $powershell @options -File $launcher -CheckOnly @portal
if ($LASTEXITCODE -ne 0) { throw 'Portal checks failed. No scheduled task was created.' }

$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = 'PT30S'
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$arguments = "$options -WindowStyle Hidden -File `"$launcher`" $portal"
$action = New-ScheduledTaskAction -Execute $powershell -Argument $arguments -WorkingDirectory $root
Register-ScheduledTask -TaskPath '\' -TaskName $name -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings -Description "Start the native portal on port $Port after $user signs in." | Out-Null
Write-Host "Created '$name' for $user. The portal will start at your next sign-in."
