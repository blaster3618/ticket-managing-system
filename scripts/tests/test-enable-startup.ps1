$ErrorActionPreference = 'Stop'
$temp = Join-Path ([IO.Path]::GetTempPath()) ('portal startup ' + [guid]::NewGuid().ToString('N'))
$scripts = Join-Path $temp 'scripts'
$setup = Join-Path $scripts 'enable-startup.ps1'
$launchers = Join-Path $temp 'launchers'
$launcher = Join-Path $launchers 'start-local.ps1'
$legacy = Join-Path $temp 'start-local.ps1'
$tasks = @{}

# Build real Windows task definitions, but keep the scheduler and portal out of this test.
function Get-TestStartupTask { $tasks.Values }
function Register-TestStartupTask($TaskPath, $TaskName, $Action, $Trigger, $Principal, $Settings, $Description) {
    $tasks.Add($TaskName, $PSBoundParameters)
}

New-Item -ItemType Directory -Path $scripts,$launchers | Out-Null
try {
    # The ScheduledTasks module can auto-load and replace same-named mock functions.
    $source = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\enable-startup.ps1') -Raw
    $source = $source.Replace('Get-ScheduledTask ', 'Get-TestStartupTask ').Replace('Register-ScheduledTask ', 'Register-TestStartupTask ')
    if ($source -match 'Register-ScheduledTask' -or $source -notmatch 'Register-TestStartupTask ') { throw 'Unsafe test copy.' }
    Set-Content -LiteralPath $setup -Value $source
    Set-Content -LiteralPath $launcher -Value 'exit 1'
    try { & $setup; throw 'Failed preflight was accepted.' }
    catch { if ($_.Exception.Message -notlike 'Portal checks failed*') { throw } }
    if ($tasks.Count) { throw 'Failed preflight registered a task.' }

    Set-Content -LiteralPath $launcher -Value '
param([switch]$CheckOnly, [switch]$Lan, [int]$Port)
$expectedPort = if ($Lan) { 18080 } else { 8080 }
if (!$CheckOnly -or $Port -ne $expectedPort) { exit 1 }
Write-Output "OK $Port"
'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '..\..\start-local.ps1') -Destination $legacy
    $forwarded = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $legacy -CheckOnly -Lan -Port 18080
    if ($LASTEXITCODE -ne 0 -or $forwarded -ne 'OK 18080') { throw 'Existing sign-in task arguments were lost.' }
    $name = 'Ticket Support System - Start at sign-in'
    $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    & $setup 6>$null
    $task = $tasks[$name]
    if (!$task -or $task.TaskPath -ne '\' -or $task.Action.WorkingDirectory -ne $temp -or
        !$task.Action.Arguments.EndsWith("-File `"$launcher`" -Port 8080") -or
        $task.Trigger.UserId -ne $user -or $task.Trigger.Delay -ne 'PT30S' -or
        $task.Principal.UserId -ne $user -or $task.Principal.LogonType -ne 'Interactive' -or
        $task.Principal.RunLevel -ne 'Limited' -or $task.Settings.ExecutionTimeLimit -ne 'PT0S' -or
        $task.Settings.MultipleInstances -ne 'IgnoreNew' -or $task.Settings.RestartCount -ne 3) {
        throw 'Unexpected default startup definition.'
    }
    try { & $setup -Lan; throw 'Existing task was replaced.' }
    catch { if ($_.Exception.Message -notlike '*already exists*') { throw } }

    $tasks.Clear()
    & $setup -Lan -Port 18080 6>$null
    if (!$tasks[$name].Action.Arguments.EndsWith("-File `"$launcher`" -Port 18080 -Lan")) {
        throw 'Trusted LAN or port selection was lost.'
    }
    Write-Output 'Windows sign-in checks passed. No tasks were registered.'
}
finally {
    Remove-Item -LiteralPath $legacy,$launcher,$setup -ErrorAction SilentlyContinue
    [IO.Directory]::Delete($launchers)
    [IO.Directory]::Delete($scripts)
    [IO.Directory]::Delete($temp)
}
