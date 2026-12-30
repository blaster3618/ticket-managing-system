#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
Run this file from the private ops\StandardLayout-v1 directory. Use the same
parameters for Install, Check and Remove. Sync is the task's entry point.
The task reconciles links and optionally retires a superseded release. It never initiates a switch.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Install','Check','Remove','Sync')][string]$Action,
    [Parameter(Mandatory)][string]$Root,
    [Parameter(Mandatory)][string]$Admin,
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_.-]{1,100}$')][string]$TaskName,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$PythonSha256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$GuardSha256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$PortalSha256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$SyncSha256,
    [ValidatePattern('^[0-9a-fA-F]{64}$')][string]$RetentionSha256
)
$ErrorActionPreference = 'Stop'

function Assert-LocalPath([string]$Path) {
    if ($Path -notmatch '^[a-zA-Z]:\\[^:"%<>\x00-\x1f]+$' -or $Path.EndsWith('\') -or
        [IO.Path]::GetFullPath($Path) -ne $Path) { throw "Use a canonical local path ($Path)" }
    $item = Get-Item -LiteralPath $Path -Force
    while ($item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected link ($Path)" }
        if ($item -is [IO.DirectoryInfo]) { $item = $item.Parent } else { $item = $item.Directory }
    }
}
function Assert-Private([string]$Path) {
    Assert-LocalPath $Path
    $acl = Get-Acl -LiteralPath $Path
    $allowed = @('S-1-5-18','S-1-5-32-544')
    $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
    $ids = @($rules | Where-Object AccessControlType -eq Allow | ForEach-Object { $_.IdentityReference.Value })
    if (@($ids | Where-Object { $_ -notin $allowed }).Count -or
        @($allowed | Where-Object { $_ -notin $ids }).Count) {
        throw "Only SYSTEM and Administrators may access $Path"
    }
}
function Assert-Pin([string]$Path, [string]$Expected) {
    Assert-LocalPath $Path
    if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Expected) {
        throw "Review changed component ($Path)"
    }
}

$private = "$Root\ops\StandardLayout-v1"
$installer = "$private\install-refresh.ps1"
$sync = "$private\sync_windows.py"
$python = "$Root\tools\python312\python.exe"
$guard = "$Root\ops\ReleaseControls-v1\guard.py"
if ($PSCommandPath -ne $installer) { throw 'Run the installed private copy of install-refresh.ps1' }
Assert-Private $private
Assert-Private $installer
if ($Action -ne 'Remove') {
    Assert-Private $Admin
    Assert-Private $sync
    Assert-Pin $python $PythonSha256
    Assert-Pin $sync $SyncSha256
    Assert-Pin $guard $GuardSha256
    Assert-Pin "$Admin\portal.py" $PortalSha256
    if ($RetentionSha256 -and $Action -ne 'Sync') {
        Assert-Private "$private\retention.py"
        Assert-Pin "$private\retention.py" $RetentionSha256
    }
}
if ($Action -eq 'Sync') {
    $extra = @()
    if ($RetentionSha256) { $extra = @('--retention-sha256', $RetentionSha256) }
    & $python -I -B -S $sync --root $Root --admin $Admin --portal-sha256 $PortalSha256 --guard-sha256 $GuardSha256 @extra
    if ($LASTEXITCODE -ne 0) { throw "Check administration links and release cleanup ($LASTEXITCODE)" }
    return
}

$shell = [Environment]::SystemDirectory + '\WindowsPowerShell\v1.0\powershell.exe'
$arguments = @(
    '-NoLogo -NonInteractive -NoProfile -File', ('"{0}"' -f $installer), '-Action Sync',
    '-Root', ('"{0}"' -f $Root), '-Admin', ('"{0}"' -f $Admin), '-TaskName', $TaskName,
    '-PythonSha256', $PythonSha256, '-GuardSha256', $GuardSha256,
    '-PortalSha256', $PortalSha256, '-SyncSha256', $SyncSha256
) -join ' '
if ($RetentionSha256) { $arguments += " -RetentionSha256 $RetentionSha256" }
$task = Get-ScheduledTask -TaskPath '\' | Where-Object TaskName -eq $TaskName
if ($Action -eq 'Install') {
    if ($task) { throw 'Task already exists. Check it before replacing it.' }
    # Without a Duration element the one-minute interval repeats indefinitely.
    $start = (Get-Date).AddMinutes(1).ToString('yyyy-MM-ddTHH:mm:ss')
    $xml = @"
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Refresh portal administration links after approved release changes.</Description></RegistrationInfo>
  <Triggers><TimeTrigger>
    <Repetition><Interval>PT1M</Interval></Repetition>
    <StartBoundary>$start</StartBoundary><Enabled>true</Enabled>
  </TimeTrigger></Triggers>
  <Principals><Principal id="LocalSystem"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT3M</ExecutionTimeLimit>
  </Settings>
  <Actions Context="LocalSystem"><Exec>
    <Command>$([Security.SecurityElement]::Escape($shell))</Command>
    <Arguments>$([Security.SecurityElement]::Escape($arguments))</Arguments>
    <WorkingDirectory>$([Security.SecurityElement]::Escape($private))</WorkingDirectory>
  </Exec></Actions>
</Task>
"@
    Register-ScheduledTask -TaskName $TaskName -TaskPath '\' -Xml $xml | Out-Null
    $task = Get-ScheduledTask -TaskName $TaskName -TaskPath '\'
}
if (!$task -or @($task.Actions).Count -ne 1 -or $task.Actions[0].Execute -ne $shell -or
    $task.Actions[0].Arguments -ne $arguments -or $task.Actions[0].WorkingDirectory -ne $private -or
    $task.Principal.UserId -notin 'SYSTEM','NT AUTHORITY\SYSTEM','S-1-5-18') {
    throw 'Missing or unrelated task. Verify the name, paths and registered digests.'
}
if ($Action -eq 'Remove') {
    Unregister-ScheduledTask -InputObject $task -Confirm:$false
    return
}
if (!$task.Settings.Enabled -or !$task.Settings.StartWhenAvailable -or
    $task.Settings.MultipleInstances -ne 'IgnoreNew' -or @($task.Triggers).Count -ne 1 -or
    !$task.Triggers[0].Enabled -or $task.Triggers[0].Repetition.Interval -ne 'PT1M' -or
    $task.Triggers[0].Repetition.Duration -or $task.Triggers[0].EndBoundary) {
    throw 'Review link refresh schedule'
}
Get-ScheduledTaskInfo -InputObject $task | Select-Object TaskName, LastRunTime, LastTaskResult, NextRunTime
