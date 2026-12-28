param([int]$WaitForLauncher)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
[int]$port = if ($env:PORTAL_PORT) { $env:PORTAL_PORT } else { 8080 }
if ($port -lt 1 -or $port -gt 65535) { throw 'PORTAL_PORT must be between 1 and 65535.' }
$url = "http://127.0.0.1:$port/"

# Reopen a running portal without starting a second supervisor or rebuilding Docker.
for ($attempt = 0; $attempt -lt 120; $attempt++) {
    if ($WaitForLauncher -and !(Get-Process -Id $WaitForLauncher -ErrorAction SilentlyContinue)) { return }
    try {
        $page = Invoke-WebRequest -Uri "${url}accounts/login/" -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 2
    } catch {
        if (!$_.Exception.Response -and !$WaitForLauncher) { break }
        if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -ne 503) {
            throw "The portal is unavailable on port $port. Check which program is using this port."
        }
        Start-Sleep -Seconds 1
        continue
    }
    if ($page.Content -notlike '*<meta name="ticket-portal" content="login">*') {
        throw "Another website is using port $port. Close it before starting the portal."
    }
    Start-Process -FilePath $url
    return
}
if ($WaitForLauncher -or $attempt -eq 120) { throw "The portal did not become ready at $url" }

$native = (Test-Path -LiteralPath '.local/dev-env.ps1') -or (Test-Path -LiteralPath '.local/user-runtime/.local/dev-env.ps1')
if ($native -and (Test-Path -LiteralPath '.portable/portal.env')) {
    $preference = '.local/open-mode.txt'
    $choice = if (Test-Path -LiteralPath $preference) { Get-Content -LiteralPath $preference -Raw }
    if ($choice -notin 'Native','Docker') {
        Write-Host 'Two installations are configured. Each has its own database.'
        $choice = switch (Read-Host 'Choose 1 for Native or 2 for Docker') {
            '1' { 'Native' }
            '2' { 'Docker' }
            default { throw 'No installation selected. Nothing was started.' }
        }
        Set-Content -LiteralPath $preference -Value $choice -NoNewline
    }
    Write-Host "Opening $choice. To choose again, delete $preference."
    $native = $choice -eq 'Native'
}
if ($native) {
    # The native launcher stays in this window so Ctrl+C still stops its workers.
    Start-Process -FilePath powershell.exe -WindowStyle Hidden -ArgumentList (
        "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -WaitForLauncher $PID"
    )
    & .\launchers\start-local.ps1 -Port $port
} else {
    & .\launchers\start-portable.ps1 -StartDesktop
    if (!$?) { exit 1 }
    Start-Process -FilePath $url
}
