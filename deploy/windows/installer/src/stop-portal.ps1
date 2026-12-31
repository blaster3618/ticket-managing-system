# Setup runs this as the original, unprivileged user. Match the selected installation only.
param([Parameter(Mandatory)][string]$InstallRoot)
# Setup can inherit an incompatible module path from PowerShell 7.
$env:PSModulePath = "$PSHOME\Modules"
$ErrorActionPreference = 'Stop'

function Assert-PortalPath([string]$Path) {
    if ($Path -notmatch '^[A-Za-z]:\\' -or [IO.Path]::GetFullPath($Path) -ne $Path -or
        [IO.DriveInfo]::new($Path.Substring(0,3)).DriveType -ne 'Fixed') { throw 'Unexpected path' }
    while ($Path) {
        if ([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected path' }
        $Path = [IO.Path]::GetDirectoryName($Path)
    }
}

function Get-PortalLaunchers($Processes, [string]$Root) {
    $python = "$Root\Runtime\Python\python.exe"
    $launcher = [regex]::Escape("$Root\Launchers\start-local.ps1")
    $supervisor = [regex]::Escape("$Root\Application\scripts\local_runtime.py")
    $runtime = [regex]::Escape("$Root\Runtime")
    $shell = [regex]::Escape("$PSHOME\powershell.exe")
    $ports = '(?: -Port \d{1,5})?(?: -(?:MailWorker|AutomationWorker))?'
    $pattern = '^"?' + $shell + '"? (?:-NoProfile |-NonInteractive |-WindowStyle Hidden |-ExecutionPolicy RemoteSigned )*-File "' + $launcher + '"' + $ports + '$'
    foreach ($child in $Processes) {
        if ($child.ExecutablePath -ne $python) { continue }
        $command = $child.CommandLine.Trim().Replace('/','\')
        $match = '^"?' + [regex]::Escape($python) + '"? (?:-B )?-u "' + $supervisor +
            '" --runtime "' + $runtime + '" --port \d{1,5} --parent-pid ' + $child.ParentProcessId + '(?: --mail-worker| --lan (?:\d{1,3}\.){3}\d{1,3})?$'
        if ($command -notmatch $match) { continue }
        $parent = @($Processes | Where-Object {
            $_.ProcessId -eq $child.ParentProcessId -and $_.ExecutablePath -eq "$PSHOME\powershell.exe" -and
            $_.CommandLine.Trim().Replace('/','\') -match $pattern -and $_.CreationDate -le $child.CreationDate
        })
        if ($parent.Count -ne 1) { throw 'Unverified launcher' }
        [pscustomobject]@{ Launcher=$parent[0]; Supervisor=$child }
    }
}

function Get-PortalProcesses {
    Get-CimInstance -ClassName Win32_Process -Filter "Name='python.exe' OR Name='powershell.exe' OR Name='postgres.exe' OR Name='pg_dump.exe' OR Name='pg_restore.exe' OR Name='age.exe'"
}

function Get-PortalActivity($Processes, [string]$Root, $Pairs) {
    $bin = "$Root\Runtime\PostgreSQL\bin"
    $launch = [regex]::Escape("$Root\Launchers\start-local.ps1")
    $scripts = [regex]::Escape("$Root\Application\scripts\")
    $manage = [regex]::Escape("$Root\Application\manage.py")
    foreach ($item in $Processes) {
        $command = ([string]$item.CommandLine).Replace('/','\')
        if ($item.ExecutablePath -in @("$bin\pg_dump.exe","$bin\pg_restore.exe","$Root\Runtime\Tools\age\age.exe")) { return 61 }
        if ($item.ExecutablePath -eq "$PSHOME\powershell.exe" -and $command -match $launch -and
            $item.ProcessId -notin $Pairs.Launcher.ProcessId) { return 62 }
        if ($item.ExecutablePath -ne "$Root\Runtime\Python\python.exe") { continue }
        if ($command -match '(weekly_backup|recovery|restore_data)\.py') { return 61 }
        if ($command -match ($scripts + 'local_runtime\.py') -and
            $item.ProcessId -notin $Pairs.Supervisor.ProcessId) { return 62 }
        if (!$Pairs.Count -and ($command -match ($scripts + 'runtime_child\.py') -or
            $command -match $manage)) { return 62 }
    }
    return 0
}

function Open-PortalProcess($Record) {
    $process = [Diagnostics.Process]::GetProcessById($Record.ProcessId)
    # Pin the process before querying again so a reused PID cannot become the stop target.
    [void]$process.Handle
    $current = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$($process.Id)"
    if ($process.HasExited -or $current.CreationDate -ne $Record.CreationDate -or
        $process.Path -ne $Record.ExecutablePath -or $current.CommandLine -cne $Record.CommandLine -or
        (Invoke-CimMethod -InputObject $current -MethodName GetOwnerSid).Sid -ne $identity.User.Value) {
        $process.Dispose()
        throw 'Process changed or owned by another user'
    }
    return $process
}

function Get-PortalDatabase($Processes, [string]$Cluster, [string]$Bin, [switch]$AllowBoot) {
    $file = "$Cluster\postmaster.pid"
    if (!(Test-Path -LiteralPath $file)) { return }
    Assert-PortalPath $file
    $lines = [IO.File]::ReadAllLines($file)
    if ($lines.Count -lt 4 -or $lines[0] -notmatch '^[1-9][0-9]{0,9}\z' -or
        $lines[1].Replace('/','\') -ne $Cluster -or [IO.Path]::GetFullPath($lines[1]) -ne $Cluster) {
        throw 'Unknown database'
    }
    $path = [regex]::Escape($Cluster)
    $dataArg = '(?:^|\s)-D\s+(?:"' + $path + '"|' + $path + ')(?:\s|$)'
    $matchesById = @($Processes | Where-Object { $_.ProcessId -eq [int]$lines[0] })
    if ($matchesById.Count -ne 1) { throw 'Unexpected database server' }
    $server = $matchesById[0]
    $exe = "$Bin\postgres.exe"
    if ($server.SessionId -eq 0) {
        # Desktop users cannot always read session-0 command lines. Only request a cooperative stop.
        if (!$AllowBoot -or $server.Name -ne 'postgres.exe' -or $lines[2] -notmatch '^[1-9][0-9]{0,10}\z' -or
            !$server.CreationDate -or [Math]::Abs(([DateTimeOffset]$server.CreationDate).ToUnixTimeSeconds() - [long]$lines[2]) -gt 30 -or
            ($server.ExecutablePath -and $server.ExecutablePath -ne $exe) -or
            ($server.CommandLine -and $server.CommandLine.Replace('/','\') -notmatch $dataArg) -or
            (Invoke-CimMethod -InputObject $server -MethodName GetOwnerSid).Sid -ne $identity.User.Value -or
            (Get-PortalImagePath $server.ProcessId) -ne $exe) { throw 'Unexpected boot database' }
        return [pscustomobject]@{ ProcessId=$server.ProcessId; CreationDate=$server.CreationDate; BootEpoch=$lines[2] }
    }
    if ($server.ExecutablePath -ne $exe -or $server.CommandLine.Replace('/','\') -notmatch $dataArg) {
        throw 'Unexpected database server'
    }
    return $server
}

function Request-BootStop($Database, [string]$Cluster) {
    $logs = Join-Path (Split-Path -Parent $Cluster) 'Logs'
    Assert-PortalPath $logs
    $request = "$logs\stop-boot-$($Database.ProcessId)-$($Database.BootEpoch).request"
    [IO.File]::Open($request, 'CreateNew', 'Write', 'None').Dispose()
    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    do {
        Start-Sleep -Milliseconds 400
        if (!(Test-Path -LiteralPath "$Cluster\postmaster.pid")) {
            $current = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$($Database.ProcessId)"
            if (!$current -or $current.CreationDate -ne $Database.CreationDate) { return 0 }
        }
    } while ([DateTime]::UtcNow -lt $deadline)
    return 63
}

try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 20 }
    $programs = [Environment]::GetFolderPath('ProgramFiles')
    if (!$programs -or $InstallRoot -notin @("$programs\Ticket Support System","$programs\Ticket Support System - Imported")) { exit 11 }
    $marker = "$InstallRoot\Application\.local\state-dir.txt"
    $bin = "$InstallRoot\Runtime\PostgreSQL\bin"
    $control = "$bin\pg_ctl.exe"
    foreach ($file in @($marker, "$InstallRoot\Manifest.json", $control)) { Assert-PortalPath $file }
    $manifest = [IO.File]::ReadAllText("$InstallRoot\Manifest.json") | ConvertFrom-Json
    if ($manifest.product -ne 'Ticket Support System' -or $manifest.platform -ne 'Windows x64' -or
        (Get-FileHash -LiteralPath $control -Algorithm SHA256).Hash -ne $manifest.file_sha256.'Runtime/PostgreSQL/bin/pg_ctl.exe') { exit 11 }
    $state = [IO.File]::ReadAllLines($marker)
    if ($state.Count -ne 1) { exit 11 }
    $cluster = "$($state[0])\Database"
    Assert-PortalPath "$bin\postgres.exe"
    Assert-PortalPath "$cluster\PG_VERSION"
    if ([IO.File]::ReadAllText("$cluster\PG_VERSION").Trim() -ne '17') { exit 11 }
    $processes = @(Get-PortalProcesses)
    $launchers = @(Get-PortalLaunchers $processes $InstallRoot)
    $busy = Get-PortalActivity $processes $InstallRoot $launchers
    if ($busy) { exit $busy }
    . (Join-Path $PSScriptRoot 'boot-process.ps1')
    $database = Get-PortalDatabase $processes $cluster $bin -AllowBoot:(!$launchers.Count)
    if ($database.BootEpoch) { exit (Request-BootStop $database $cluster) }
    if ($database) { $server = Open-PortalProcess $database }
    $pairs = @(foreach ($pair in $launchers) {
        [pscustomobject]@{Launcher=(Open-PortalProcess $pair.Launcher); Supervisor=(Open-PortalProcess $pair.Supervisor)}
    })
    # The supervisor watches this parent handle. On exit it drains and stops its owned
    # web and email workers. Never terminate Python, PostgreSQL or a process by image name.
    foreach ($pair in $pairs) { $pair.Launcher.Kill() }
    foreach ($pair in $pairs) {
        if (!$pair.Supervisor.WaitForExit(45000)) { exit 62 }
    }
    $remaining = @(Get-PortalProcesses)
    $busy = Get-PortalActivity $remaining $InstallRoot @()
    if ($busy) { exit $busy }
    if ($database -and !$server.HasExited) {
        $again = Get-PortalDatabase $remaining $cluster $bin
        if (!$again -or $again.ProcessId -ne $server.Id -or $server.HasExited) { exit 63 }
        & $control -D $cluster -w -t 45 -m fast stop | Out-Null
        if ($LASTEXITCODE -ne 0 -or !$server.WaitForExit(5000)) { exit 63 }
    }
    if (Test-Path -LiteralPath "$cluster\postmaster.pid") { exit 63 }
    exit 0
} catch {
    exit 60
}
