# Run on Windows with the ScheduledTasks module. Build real CIM definitions, never register a task.
$ErrorActionPreference = 'Stop'
$tempRoot = [IO.Path]::GetTempPath()
$temp = Join-Path $tempRoot ('portal production ' + [guid]::NewGuid().ToString('N'))
$first = Join-Path $temp 'release one'
$second = Join-Path $temp 'release two'
$scripts = Join-Path $first 'deploy\windows'
$configDir = Join-Path $temp 'private configuration'
$settingsFile = Join-Path $configDir 'production.env'
$recordFile = Join-Path $configDir 'deployment.json'
$installedBoot = Join-Path $configDir 'boot.ps1'
$data = Join-Path $temp 'portal data'
$stopFile = Join-Path $data 'stop.request'
$mock = @{ Task = $null; Fail = ''; Calls = @() }

function Get-TestPortalTask($TaskPath, $TaskName) {
    if ($mock.Task -and (Test-Path -LiteralPath $stopFile)) { $mock.Task.State = 'Ready' }
    $mock.Task
}
function Register-TestPortalTask($TaskPath, $TaskName, $Trigger, $Action, $Settings, $User, $Password, $RunLevel, $Description) {
    if ($mock.Fail -eq 'registration') { throw 'Simulated registration failure.' }
    if ($TaskPath -ne '\' -or $User -ne 'TestAccount' -or !$Password -or $RunLevel -ne 'Limited' -or
        $Trigger.CimClass.CimClassName -ne 'MSFT_TaskBootTrigger' -or
        $Settings.ExecutionTimeLimit -ne 'PT0S' -or $Settings.MultipleInstances -ne 'IgnoreNew' -or
        !$Settings.StartWhenAvailable -or $Settings.RestartCount -ne 10 -or $Settings.RestartInterval -ne 'PT1M' -or
        $Action.WorkingDirectory -ne $configDir -or !$Action.Arguments.EndsWith("-File `"$installedBoot`"")) {
        throw 'Unexpected production task definition.'
    }
    $mock.Task = [PSCustomObject]@{ TaskName = $TaskName; Actions = @($Action); State = 'Ready' }
}
function Start-TestPortalTask($TaskPath, $TaskName) {
    if ($TaskName -ne $mock.Task.TaskName -or (Test-Path -LiteralPath $stopFile)) { throw 'Unsafe start.' }
    $mock.Task.State = 'Running'
    $mock.Calls += 'start'
}
function Assert-PortalFailure([scriptblock]$Operation, $Expected) {
    try { & $Operation 6>$null } catch { if ($_.Exception.Message -notlike $Expected) { throw }; return }
    throw "Expected failure matching $Expected"
}
function Assert-PortalDeployment($Active, $Previous, [bool]$Stopped) {
    $record = Get-Content -LiteralPath $recordFile -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($record.Active -ne $Active -or $record.Previous -ne $Previous -or $record.Config -ne $settingsFile -or
        $record.State -ne $data -or (Test-Path -LiteralPath $stopFile) -ne $Stopped) {
        throw 'Unexpected production manifest or stop marker.'
    }
}

[IO.Directory]::CreateDirectory($temp) | Out-Null
try {
    foreach ($dir in @($scripts, $configDir, $data)) { [IO.Directory]::CreateDirectory($dir) | Out-Null }
    Set-Content -LiteralPath $settingsFile -Value 'test configuration'
    # Rename scheduler calls in isolated copies so module autoload cannot replace the mocks.
    foreach ($name in 'common','install-service','boot','start-production','stop-production','check-production','update','rollback') {
        $source = Get-Content -LiteralPath "$PSScriptRoot\..\..\deploy\windows\$name.ps1" -Raw
        $source = $source.Replace('#Requires -RunAsAdministrator', '').Replace('python.exe', 'test-release.ps1')
        $source = $source -replace '\b(Get|Register|Start)-ScheduledTask\b', '$1-TestPortalTask'
        if ($source -match '\b(?!New-)[a-z]+-ScheduledTask\w*') { throw 'Unsafe scheduler command in test copy.' }
        Set-Content -LiteralPath "$scripts\$name.ps1" -Value $source -Encoding UTF8
    }
    foreach ($dir in @($first, $second)) {
        [IO.Directory]::CreateDirectory("$dir\.venv\Scripts") | Out-Null
        Set-Content -LiteralPath "$dir\.venv\Scripts\test-release.ps1" -Value @'
if (($args[0..3] -join ' ') -ne '-B -m deploy.windows.production --config' -or $args[4] -ne $settingsFile) {
    throw 'Invalid release arguments.'
}
$operation = $args[5]
$mock.Calls += $operation
if ($operation -eq 'describe') { @{state = $data} | ConvertTo-Json -Compress }
if ($operation -eq 'backup' -and !(Test-Path -LiteralPath $stopFile)) { throw 'Backup without stopping.' }
if ($operation -eq $mock.Fail) { exit 1 }
exit 0
'@
    }
    $credential = [PSCredential]::new('TestAccount', (ConvertTo-SecureString ([guid]::NewGuid().ToString()) -AsPlainText -Force))
    $install = { & "$scripts\install-service.ps1" -Config $settingsFile -Credential $credential }
    $update = { & "$scripts\update.ps1" -Config $settingsFile -Release $second }
    $rollback = { & "$scripts\rollback.ps1" -Config $settingsFile }
    $mock.Fail = 'registration'
    Assert-PortalFailure $install 'Simulated registration failure*'
    if ((Test-Path -LiteralPath $recordFile) -or (Test-Path -LiteralPath $installedBoot)) { throw 'Partial installation.' }
    $mock.Fail = ''
    & $install 6>$null
    Assert-PortalDeployment $first $null $false
    Assert-PortalFailure $install 'Deployment files already exist*'
    & "$scripts\start-production.ps1" -Config $settingsFile 6>$null
    & "$scripts\check-production.ps1" -Config $settingsFile 6>$null
    & "$scripts\stop-production.ps1" -Config $settingsFile 6>$null
    Assert-PortalDeployment $first $null $true
    $mock.Calls = @()
    & $installedBoot
    if ($mock.Calls.Count) { throw 'Stopped deployment ran on reboot.' }
    # Existing proxy installations can have a custom, administrator-owned bootstrap.
    Add-Content -LiteralPath $installedBoot -Value '# External proxy adapter'
    $bootHash = (Get-FileHash -LiteralPath $installedBoot).Hash
    & $update 6>$null
    Assert-PortalDeployment $second $first $false
    if ((Get-FileHash -LiteralPath $installedBoot).Hash -ne $bootHash) { throw 'Update replaced the installed bootstrap.' }
    if (($mock.Calls -join ',') -notlike 'describe,verify,backup,publish,*,start,check') { throw 'Unexpected release switch order.' }
    & $rollback 6>$null
    Assert-PortalDeployment $first $second $false
    if ((Get-FileHash -LiteralPath $installedBoot).Hash -ne $bootHash) { throw 'Rollback replaced the installed bootstrap.' }

    $mock.Fail = 'verify'
    Assert-PortalFailure $update 'Production verify failed*'
    Assert-PortalDeployment $first $second $false
    $mock.Fail = 'backup'
    Assert-PortalFailure $update 'Production backup failed*'
    Assert-PortalDeployment $first $second $true
    $mock.Fail = 'check'
    Assert-PortalFailure $update 'Production check failed*'
    Assert-PortalDeployment $second $first $true
    $mock.Fail = ''
    & $rollback 6>$null
    Assert-PortalDeployment $first $second $false
    $mock.Fail = 'upgrade'
    Assert-PortalFailure { & "$scripts\update.ps1" -Config $settingsFile -Release $second -AllowMigrations } 'Production upgrade failed*'
    Assert-PortalDeployment $first $null $true
    Assert-PortalFailure $rollback 'No previous compatible release*'
    Write-Output 'Windows production tests passed. No tasks were registered or started.'
} finally {
    $testPath = (Get-Item -LiteralPath $temp).FullName
    if ([IO.Path]::GetDirectoryName($testPath) -ne $tempRoot.TrimEnd('\') -or
        [IO.Path]::GetFileName($testPath) -notmatch '^portal production [a-f0-9]{32}$') { throw 'Unexpected test path.' }
    Remove-Item -LiteralPath $testPath -Recurse -Force
}
