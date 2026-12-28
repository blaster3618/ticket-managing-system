param(
    [string]$Runtime = (Split-Path -Parent $PSScriptRoot),
    [ValidateRange(1,65535)][int]$Port = 8080,
    [switch]$CheckOnly,
    [switch]$Lan,
    [Alias('AutomationWorker')][switch]$MailWorker
)
$ErrorActionPreference = 'Stop'
$portalRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $portalRoot
$logFolder = Join-Path $portalRoot '.local/logs'
New-Item -ItemType Directory -Path $logFolder -Force | Out-Null
$launcherLog = Join-Path $logFolder ("launcher-" + (Get-Date -Format 'yyyy-MM-dd_HHmmss') + "-$PID.log")
Start-Transcript -LiteralPath $launcherLog -Append | Out-Null
try {
    if (!$MailWorker -and !$CheckOnly) {
        $bindAddress = if ($Lan) { [System.Net.IPAddress]::Any } else { [System.Net.IPAddress]::Loopback }
        $listener = [System.Net.Sockets.TcpListener]::new($bindAddress, $Port)
        try {
            $listener.Server.ExclusiveAddressUse = $true
            $listener.Start()
        } catch {
            throw "Web port $Port is unavailable (already in use or reserved by Windows). Close the other portal or run .\launchers\start-local.ps1 -Port 18080."
        } finally { $listener.Stop() }
    }
    # Use the configured local runtime when this project has no runtime of its own.
    if (!$PSBoundParameters.ContainsKey('Runtime') -and !(Test-Path -LiteralPath "$Runtime/.local/dev-env.ps1")) {
        $Runtime = Join-Path $portalRoot '.local/user-runtime'
    }
    if (!(Test-Path -LiteralPath "$Runtime/.local/dev-env.ps1")) {
        throw 'Native setup is missing. Follow docs/native-install.md or pass -Runtime with the folder containing .local/dev-env.ps1.'
    }
    $Runtime = (Resolve-Path -LiteralPath $Runtime).Path
    $python = (Resolve-Path -LiteralPath "$Runtime/.venv/Scripts/python.exe").Path
    . "$Runtime/.local/dev-env.ps1"
    if (Test-Path -LiteralPath "$portalRoot/.local/mail-env.ps1") { . "$portalRoot/.local/mail-env.ps1" }
    if (Test-Path -LiteralPath "$portalRoot/.local/backup-env.ps1") { . "$portalRoot/.local/backup-env.ps1" }
    $env:DJANGO_SETTINGS_MODULE = 'config.pilot'
    $env:DJANGO_ALLOWED_HOSTS = 'localhost,127.0.0.1'
    if ($Lan) {
        . (Join-Path $portalRoot 'scripts/lan-addresses.ps1')
        $lanAddresses = @(Get-PortalLanAddresses)
        $hosts = @('localhost', '127.0.0.1', [System.Net.Dns]::GetHostName()) + $lanAddresses
        $env:DJANGO_ALLOWED_HOSTS = ($hosts | Select-Object -Unique) -join ','
        Write-Host "Detected LAN addresses: $($lanAddresses -join ', ')"
        Write-Host "Allowed hosts: $env:DJANGO_ALLOWED_HOSTS"
    }
    $env:PRIVATE_ATTACHMENT_ROOT = "$portalRoot/private-attachments"
    $env:PGCONNECT_TIMEOUT = '5'
    $pg = if ($env:PORTAL_PG_BIN) { $env:PORTAL_PG_BIN } else { "$Runtime/.local/pgsql/bin" }
    & "$pg/pg_isready.exe" -q -h $env:PGHOST -p $env:PGPORT -t 3
    if ($LASTEXITCODE -ne 0) {
        if ($env:PORTAL_PG_BIN) {
            throw 'PostgreSQL is unavailable. Start the configured database service and check PGHOST and PGPORT in .local/dev-env.ps1.'
        }
        Write-Host 'Starting the local PostgreSQL database...'
        & "$pg/pg_ctl.exe" -D "$Runtime/.local/pgdata" -l "$Runtime/.local/postgres.log" -o "-h 127.0.0.1 -p $env:PGPORT" -w start
        if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL did not start. Check .local/postgres.log.' }
    }
    & $python manage.py check
    if ($LASTEXITCODE -ne 0) { throw 'Django checks failed.' }
    & $python manage.py migrate --check
    if ($LASTEXITCODE -ne 0) { throw 'Database migrations are pending. Back up the database and run manage.py migrate first.' }
    if (!$CheckOnly) {
        $supervisorArgs = @('-u', (Join-Path $portalRoot 'scripts/local_runtime.py'), '--runtime', $Runtime, '--port', "$Port", '--parent-pid', "$PID")
        if ($MailWorker) { $supervisorArgs += '--mail-worker' }
        else { Write-Host 'Email and deadline worker starts with the portal. Configure email in Settings > Email.' }
        if ($Lan) { $supervisorArgs += '--lan' }
        Write-Host "Starting Ticket Support System at http://127.0.0.1:$Port (Ctrl+C to stop)"
        if ($Lan) {
            Write-Host 'On another device connected to the same network, open a host address below (not 127.0.0.1):'
            foreach ($address in $lanAddresses) { Write-Host "  http://${address}:$Port/" }
            if (!$lanAddresses.Count) { Write-Warning 'No active physical LAN connection with a gateway was found. Connect Wi-Fi or Ethernet and restart.' }
        }
        Write-Host "Runtime logs: $logFolder"
        do {
            & $python @supervisorArgs
            $runtimeExit = $LASTEXITCODE
            if ($runtimeExit -in @(0, 3, 130, -1073741510)) { break }
            Write-Warning "Runtime stopped with exit code $runtimeExit. Restarting in 5 seconds; logs are retained."
            Start-Sleep -Seconds 5
        } while ($true)
    } elseif (!$MailWorker) {
        & $python scripts/weekly_backup.py --runtime $Runtime --check-config
        if ($LASTEXITCODE -ne 0) { throw 'Weekly backup configuration is incomplete. Check the runtime log and backup settings.' }
    }
} finally {
    Stop-Transcript | Out-Null
}
