# Setup runs this helper elevated. Only the fixed, installed launcher runs at boot, with a limited token.
param(
    [Parameter(Mandatory)][ValidateSet('Standard','Imported')][string]$Portal,
    [Parameter(Mandatory)][ValidateSet('Check','Enable','Disable')][string]$Action
)
$env:PSModulePath = "$PSHOME\Modules"
$ErrorActionPreference = 'Stop'
$product = 'Ticket Support System'
if ($Portal -eq 'Imported') { $product += ' - Imported' }
$root = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) $product
$name = "$product - Windows boot"
$description = "Start $product before sign-in (managed by Ticket Support Setup)."
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$shell = "$PSHOME\powershell.exe"
$arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' +
    $root + '\Launchers\start-local.ps1"'
$existing = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $name }
if ($existing) {
    $owner = $existing.Principal.UserId
    if ($owner -notmatch '^S-1-') {
        $owner = [Security.Principal.NTAccount]::new($owner).Translate([Security.Principal.SecurityIdentifier]).Value
    }
    if ($owner -ne $sid -or $existing.Description -ne $description -or
        $existing.Principal.LogonType -ne 'S4U' -or $existing.Principal.RunLevel -ne 'Limited' -or
        @($existing.Actions).Count -ne 1 -or $existing.Actions[0].Execute -ne $shell -or
        $existing.Actions[0].Arguments -cne $arguments -or $existing.Actions[0].WorkingDirectory -ne $root) {
        throw 'An unrelated task uses the portal boot task name.'
    }
}
if ($Action -eq 'Check') { Write-Output $sid; return }
if ($Action -eq 'Disable') {
    if ($existing) { Unregister-ScheduledTask -InputObject $existing -Confirm:$false }
    return
}
if ($existing) {
    if ($existing.State -eq 'Disabled') { Enable-ScheduledTask -InputObject $existing | Out-Null }
    return
}
$principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType S4U -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$launch = New-ScheduledTaskAction -Execute $shell -Argument $arguments -WorkingDirectory $root
Register-ScheduledTask -TaskName $name -Description $description -TaskPath '\' -Principal $principal `
    -Action $launch -Trigger $trigger -Settings $settings | Out-Null
