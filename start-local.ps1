param(
    [string]$Runtime = $PSScriptRoot,
    [int]$Port = 8000,
    [switch]$CheckOnly,
    [Alias('AutomationWorker')][switch]$MailWorker
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
# Reuse this machine's existing data until its runtime is relocated.
if (!(Test-Path -LiteralPath "$Runtime/.local/dev-env.ps1")) {
    $Runtime = Join-Path $env:USERPROFILE '.codex/worktrees/support-stages-one-to-three/Ticket Managing System'
}
if (!(Test-Path -LiteralPath "$Runtime/.local/dev-env.ps1")) {
    throw 'Local runtime not found. Pass -Runtime with the folder containing .local/dev-env.ps1.'
}
. "$Runtime/.local/dev-env.ps1"
if (Test-Path -LiteralPath "$PSScriptRoot/.local/mail-env.ps1") { . "$PSScriptRoot/.local/mail-env.ps1" }
$env:DJANGO_SETTINGS_MODULE = 'config.settings'
$env:DJANGO_ALLOWED_HOSTS = 'localhost,127.0.0.1'
$env:PRIVATE_ATTACHMENT_ROOT = "$PSScriptRoot/private-attachments"
$env:PGCONNECT_TIMEOUT = '5'
$pg = "$Runtime/.local/pgsql/bin"
& "$pg/pg_isready.exe" -h $env:PGHOST -p $env:PGPORT -t 3
if ($LASTEXITCODE -ne 0) {
    & "$pg/pg_ctl.exe" -D "$Runtime/.local/pgdata" -l "$Runtime/.local/postgres.log" -o "-h 127.0.0.1 -p $env:PGPORT" -w start
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL did not start. Check .local/postgres.log.' }
}
& $env:CLAMDSCAN_PATH --config-file $env:CLAMD_CONFIG --ping 1:1
if ($LASTEXITCODE -ne 0) {
    $scanner = Join-Path (Split-Path $env:CLAMDSCAN_PATH) 'clamd.exe'
    Start-Process -FilePath $scanner -ArgumentList ('--config-file="' + $env:CLAMD_CONFIG + '"') -WindowStyle Hidden
    & $env:CLAMDSCAN_PATH --config-file $env:CLAMD_CONFIG --ping 45:1
    if ($LASTEXITCODE -ne 0) { throw 'Virus scanner did not start. Uploads cannot be approved until it is available.' }
}
& "$Runtime/.venv/Scripts/python.exe" manage.py check
if ($LASTEXITCODE -ne 0) { throw 'Django checks failed.' }
& "$Runtime/.venv/Scripts/python.exe" manage.py migrate --check
if ($LASTEXITCODE -ne 0) { throw 'Database migrations are pending. Back up the database and run manage.py migrate first.' }
if (!$CheckOnly) {
    if ($MailWorker) {
        & "$Runtime/.venv/Scripts/python.exe" manage.py process_mail --interval 60
    } else {
        Write-Host "Running main project at http://127.0.0.1:$Port (Ctrl+C to stop)"
        & "$Runtime/.venv/Scripts/python.exe" manage.py runserver "127.0.0.1:$Port"
    }
}
