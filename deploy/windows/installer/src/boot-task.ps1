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
# S4U can still supply an administrator token in session 0. Request Basic User for the child too.
$runner = Join-Path ([Environment]::SystemDirectory) 'runas.exe'
$basic = '/trustlevel:0x20000 "\"' + $shell + '\" ' + $arguments.Replace('"','\"') + '"'
$existing = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $name }
if ($existing) {
    $owner = $existing.Principal.UserId
    if ($owner -notmatch '^S-1-') {
        $owner = [Security.Principal.NTAccount]::new($owner).Translate([Security.Principal.SecurityIdentifier]).Value
    }
    $entry = $existing.Actions[0]
    $legacy = $entry.Execute -eq $shell -and $entry.Arguments -ceq $arguments
    $current = $entry.Execute -eq $runner -and $entry.Arguments -ceq $basic
    if ($owner -ne $sid -or $existing.Description -ne $description -or
        $existing.Principal.LogonType -ne 'S4U' -or $existing.Principal.RunLevel -ne 'Limited' -or
        @($existing.Actions).Count -ne 1 -or $entry.WorkingDirectory -ne $root -or !($legacy -or $current)) {
        throw 'An unrelated task uses the portal boot task name.'
    }
}
if ($Action -eq 'Check') { Write-Output $sid; return }
if ($Action -eq 'Disable') {
    if ($existing) { Unregister-ScheduledTask -InputObject $existing -Confirm:$false }
    return
}
if (!(Test-Path -LiteralPath $runner -PathType Leaf)) { throw 'Windows Basic User launcher is unavailable.' }
$launch = New-ScheduledTaskAction -Execute $runner -Argument $basic -WorkingDirectory $root
if ($existing) {
    if ($legacy) { Set-ScheduledTask -TaskName $name -TaskPath '\' -Action $launch | Out-Null }
    if ($existing.State -eq 'Disabled') { Enable-ScheduledTask -InputObject $existing | Out-Null }
    return
}
$principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType S4U -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $name -Description $description -TaskPath '\' -Principal $principal `
    -Action $launch -Trigger $trigger -Settings $settings | Out-Null
