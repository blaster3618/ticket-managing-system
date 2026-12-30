param([switch]$StartDesktop, [switch]$Lan)
$ErrorActionPreference = 'Stop'
$portalRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $portalRoot
. (Join-Path $PSScriptRoot 'native-state.ps1')
$state = Get-NativeStateDirectory -ProjectRoot $portalRoot
if ($state) {
    $dockerFolder = Join-Path $state 'Docker'
    foreach ($name in 'portal.env','backup-identity.txt','backup-recipient.txt') {
        $item = Join-Path $dockerFolder $name
        if (!(Test-Path -LiteralPath $item -PathType Leaf) -or (Test-NativeReparsePoint -Item (Get-Item -LiteralPath $item -Force))) {
            throw 'The existing Docker configuration or recovery keys are missing or redirected. Restore them before starting Docker.'
        }
    }
    $env:PORTAL_PORTABLE_DIR = $dockerFolder.Replace('\', '/')
}
$port = if ($env:PORTAL_PORT) { $env:PORTAL_PORT } else { '8080' }
$addresses = @()
$env:PORTAL_BIND_ADDRESS = '127.0.0.1'
$env:PORTAL_HOSTS = 'localhost,127.0.0.1'
if ($Lan) {
    . (Join-Path $portalRoot 'scripts/lan-addresses.ps1')
    $addresses = @(Get-PortalLanAddresses)
    $env:PORTAL_HOSTS = (@('localhost','127.0.0.1',[System.Net.Dns]::GetHostName()) + $addresses | Select-Object -Unique) -join ','
    $env:PORTAL_BIND_ADDRESS = '0.0.0.0'
}
$dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
if (-not $dockerCommand) {
    Write-Output 'Docker CLI is unavailable. Install Docker Desktop with Linux containers, then reopen the portal. For native installation, see docs/native-install.md.'
    exit 1
}
function Get-PortalDockerEngine {
    try {
        $output = & $dockerCommand.Source info --format '{{.OSType}}' 2>$null
        if ($LASTEXITCODE -eq 0) { return ($output -join "`n").Trim().ToLowerInvariant() }
    } catch {
        # PowerShell 5 can surface native stderr as a terminating error.
    }
}
$dockerOs = Get-PortalDockerEngine
if (!$dockerOs -and $StartDesktop) {
    $desktop = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe'
    if (!(Test-Path -LiteralPath $desktop -PathType Leaf)) {
        $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    }
    if (Test-Path -LiteralPath $desktop -PathType Leaf) {
        Write-Host 'Starting Docker Desktop. Waiting for the Linux engine...'
        Start-Process -FilePath $desktop -WindowStyle Hidden
        for ($attempt = 0; !$dockerOs -and $attempt -lt 60; $attempt++) {
            Start-Sleep -Seconds 2
            $dockerOs = Get-PortalDockerEngine
        }
    }
}
if (!$dockerOs) {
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
if (!$state) { Write-Host 'For a new portal, choose Create first administrator on the host and use the code in .portable/first-admin.txt.' }
Write-Host 'Stop safely: docker compose down (never add --volumes unless deleting all container data).'
