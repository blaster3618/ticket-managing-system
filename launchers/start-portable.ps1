$ErrorActionPreference = 'Stop'
$portalRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $portalRoot
. (Join-Path $portalRoot 'scripts/lan-addresses.ps1')
$addresses = @(Get-PortalLanAddresses)
$port = if ($env:PORTAL_PORT) { $env:PORTAL_PORT } else { '8080' }
$env:PORTAL_HOSTS = (@('localhost','127.0.0.1',[System.Net.Dns]::GetHostName()) + $addresses | Select-Object -Unique) -join ','
$dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
if (-not $dockerCommand) {
    Write-Output 'Docker CLI is unavailable. Start Docker Desktop and wait until its Linux Engine is running, then retry. For native installation, see docs/native-install.md.'
    exit 1
}
$dockerInfoExit = 1
$dockerOsOutput = @()
try {
    $dockerOsOutput = & $dockerCommand.Source info --format '{{.OSType}}' 2>$null
    $dockerInfoExit = $LASTEXITCODE
}
catch {
    # PowerShell 5 can surface native stderr as a terminating error.
}
$dockerOs = ($dockerOsOutput -join "`n").Trim().ToLowerInvariant()
if ($dockerInfoExit -ne 0 -or [string]::IsNullOrWhiteSpace($dockerOs)) {
    Write-Output 'Docker Desktop is not ready. Start it and wait until the Linux Engine is running, then retry. For native installation, see docs/native-install.md.'
    exit 1
}
if ($dockerOs -ne 'linux') {
    Write-Output "Docker is using $dockerOs containers. Switch Docker Desktop to Linux containers, wait until the Engine is running, then retry. For native installation, see docs/native-install.md."
    exit 1
}
& docker compose run --build --rm setup
if ($LASTEXITCODE -ne 0) { throw 'Portable setup failed; existing data was not reset.' }
& docker compose up --build --wait --wait-timeout 120
if ($LASTEXITCODE -ne 0) { throw "Startup failed. Run docker compose logs to see the cause. Check whether port $port is already in use." }
Write-Host "This computer: http://127.0.0.1:$port/"
foreach ($address in $addresses) { Write-Host "Same-network devices: http://${address}:$port/" }
Write-Host 'Create the first administrator: docker compose exec app python manage.py createsuperuser'
Write-Host 'Stop safely: docker compose down (never add --volumes unless deleting all container data).'
