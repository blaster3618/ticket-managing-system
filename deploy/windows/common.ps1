# Shared by the administrative commands. The scheduled task uses boot.ps1 only.
$ErrorActionPreference = 'Stop'
$Config = (Get-Item -LiteralPath $Config -ErrorAction Stop).FullName
$privateDir = Split-Path -Parent $Config
$manifest = Join-Path $privateDir 'deployment.json'
$bootFile = Join-Path $privateDir 'boot.ps1'
$shellPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$bootArgs = '-NoLogo -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "' + $bootFile + '"'

function Invoke-PortalRelease([string]$Root, [string]$Operation, [string[]]$Options = @()) {
    $python = Join-Path $Root '.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Prepare the virtual environment in $Root first." }
    Push-Location -LiteralPath $Root
    try {
        & $python -B -m deploy.windows.production --config $Config $Operation @Options
        if ($Operation -eq 'check' -and $LASTEXITCODE -eq 75) {
            Write-Warning 'Scheduled maintenance is active. Recheck health after backup.'
            return
        }
        if ($LASTEXITCODE -ne 0) { throw "Production $Operation failed (exit $LASTEXITCODE)." }
    } finally { Pop-Location }
}

function Set-PortalDeployment($Deployment) {
    $tempFile = Join-Path $privateDir ([guid]::NewGuid().ToString('N') + '.tmp')
    [IO.File]::WriteAllText($tempFile, ($Deployment | ConvertTo-Json))
    if ([IO.File]::Exists($manifest)) {
        # Windows PowerShell 5.1 converts $null to an invalid empty backup path.
        [IO.File]::Replace($tempFile, $manifest, [NullString]::Value)
    } else {
        [IO.File]::Move($tempFile, $manifest)
    }
}

function Get-PortalDeployment {
    $record = Get-Content -LiteralPath $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($record.Config -ne $Config -or !$record.Active -or !$record.State -or !$record.TaskName) {
        throw 'This configuration does not match the installed deployment.'
    }
    return $record
}

function Get-PortalTask($Deployment) {
    $task = Get-ScheduledTask -TaskName $Deployment.TaskName -TaskPath '\' -ErrorAction Stop
    if (@($task).Count -ne 1 -or @($task.Actions).Count -ne 1 -or
        $task.Actions.Execute -ne $shellPath -or $task.Actions.Arguments -ne $bootArgs) {
        throw 'Unexpected scheduled task. Check the task action before continuing.'
    }
    return $task
}

function Stop-PortalTask($Deployment) {
    $task = Get-PortalTask $Deployment
    $marker = Join-Path $Deployment.State 'stop.request'
    if (![IO.File]::Exists($marker)) { [IO.File]::Open($marker, 'CreateNew', 'Write').Dispose() }
    $timeout = [DateTime]::UtcNow.AddMinutes(32)
    while ($task.State -in 'Running', 'Queued') {
        if ([DateTime]::UtcNow -gt $timeout) { throw 'Stop timed out. Inspect the supervisor and backup logs before continuing.' }
        Start-Sleep -Seconds 2
        $task = Get-PortalTask $Deployment
    }
    if ($task.State -notin 'Ready', 'Disabled') { throw 'Cannot confirm the task has stopped.' }
    Write-Host 'Portal stopped. The stop request remains active across reboots until the next explicit start.'
}

function Start-PortalTask($Deployment) {
    $task = Get-PortalTask $Deployment
    if ($task.State -ne 'Ready') { throw "Expected a ready task, found $($task.State)." }
    $settings = Invoke-PortalRelease $Deployment.Active describe | ConvertFrom-Json
    if ($settings.state -ne $Deployment.State) { throw 'The data directory changed. Review the installation before starting.' }
    $marker = Join-Path $Deployment.State 'stop.request'
    $since = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    if ([IO.File]::Exists($marker)) {
        Invoke-PortalRelease $Deployment.Active verify
        Remove-Item -LiteralPath $marker
    }
    Start-ScheduledTask -TaskPath '\' -TaskName $Deployment.TaskName
    Write-Host 'Waiting for HTTPS, assets, PostgreSQL and a fresh worker heartbeat...'
    Invoke-PortalRelease $Deployment.Active check @('--since', "$since")
}
