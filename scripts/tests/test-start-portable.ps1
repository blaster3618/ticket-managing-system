$ErrorActionPreference = 'Stop'

$sourceRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ('ticket-start-portable-' + [guid]::NewGuid().ToString('N'))
$tempScripts = Join-Path $tempRoot 'scripts'
$launchers = Join-Path $tempRoot 'launchers'
$fakeBin = Join-Path $tempRoot 'bin'
$dockerLog = Join-Path $tempRoot 'compose.log'
$stateRoot = Join-Path ([IO.Path]::GetTempPath()) ('ticket-native-state-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $tempScripts,$launchers,$fakeBin | Out-Null
Copy-Item -LiteralPath (Join-Path $sourceRoot 'launchers\start-portable.ps1') -Destination $launchers
Copy-Item -LiteralPath (Join-Path $sourceRoot 'launchers\open-portal.ps1') -Destination $launchers
Copy-Item -LiteralPath (Join-Path $sourceRoot 'launchers\native-state.ps1') -Destination $launchers
New-Item -ItemType File -Path (Join-Path $tempRoot 'compose.yaml') | Out-Null
Set-Content -LiteralPath (Join-Path $tempScripts 'lan-addresses.ps1') -Value "function Get-PortalLanAddresses { '192.0.2.8' }"
@'
@echo off
if "%1"=="info" (
  if "%DOCKER_INFO_MODE%"=="unavailable" (
    echo error during connect: open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified. 1>&2
    exit /b 1
  )
  if "%DOCKER_INFO_MODE%"=="windows" echo windows
  if "%DOCKER_INFO_MODE%"=="linux" echo linux
  exit /b 0
)
if "%1"=="compose" (
  if not exist compose.yaml exit /b 1
  if defined EXPECTED_PORTABLE_DIR if not "%PORTAL_PORTABLE_DIR%"=="%EXPECTED_PORTABLE_DIR%" exit /b 1
  >>"%DOCKER_LOG%" echo %PORTAL_BIND_ADDRESS% %PORTAL_HOSTS%
  exit /b 0
)
exit /b 0
'@ | Set-Content -LiteralPath (Join-Path $fakeBin 'docker.cmd')

$originalPath = $env:Path
$originalMode = $env:DOCKER_INFO_MODE
$originalLog = $env:DOCKER_LOG
$originalPort = $env:PORTAL_PORT
$originalPrograms = $env:ProgramFiles
$originalLocal = $env:LOCALAPPDATA
$originalExpected = $env:EXPECTED_PORTABLE_DIR
$originalLocation = Get-Location
try {
    $env:Path = "$fakeBin;$originalPath"
    $env:DOCKER_LOG = $dockerLog

    function Invoke-Launcher($mode, [switch]$Lan) {
        $env:DOCKER_INFO_MODE = $mode
        if (Test-Path -LiteralPath $dockerLog) { Remove-Item -LiteralPath $dockerLog -Force }
        $options = @()
        if ($Lan) { $options += '-Lan' }
        $output = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $launchers 'start-portable.ps1') @options 2>&1
        $code = $LASTEXITCODE
        [pscustomobject]@{
            Code = $code
            Output = ($output -join "`n")
            Compose = (Test-Path -LiteralPath $dockerLog)
        }
    }

    $unavailable = Invoke-Launcher 'unavailable'
    if ($unavailable.Code -eq 0 -or $unavailable.Compose -or $unavailable.Output -notmatch 'Docker Desktop is not ready' -or $unavailable.Output -match 'dockerDesktopLinuxEngine') {
        throw 'Unavailable-engine handling did not fail cleanly or invoked Compose.'
    }

    $windows = Invoke-Launcher 'windows'
    if ($windows.Code -eq 0 -or $windows.Compose -or $windows.Output -notmatch 'Linux containers') {
        throw 'Windows-container mode was not rejected before Compose.'
    }

    $shared = Invoke-Launcher 'linux' -Lan
    if ($shared.Code -ne 0 -or $shared.Output -notmatch 'Same-network devices' -or
        (Get-Content -LiteralPath $dockerLog -First 1) -notlike '0.0.0.0 localhost,127.0.0.1,*,192.0.2.8') {
        throw 'Explicit LAN mode must keep local access and include the LAN address.'
    }
    $linux = Invoke-Launcher 'linux'
    if ($linux.Code -ne 0 -or -not $linux.Compose -or (Get-Content -LiteralPath $dockerLog).Count -ne 2) {
        throw 'Linux-engine success did not proceed through both Compose commands.'
    }
    if ($linux.Output -match 'Same-network devices' -or
        (Get-Content -LiteralPath $dockerLog | Where-Object { $_ -ne '127.0.0.1 localhost,127.0.0.1' })) {
        throw 'A default Docker start must stay on this computer.'
    }

    # Exercise the double-click entry point without opening a browser, Docker Desktop or a portal.
    $open = Join-Path $launchers 'open-portal.ps1'
    $env:PORTAL_PORT = '18080'
    $env:ProgramFiles = $tempRoot
    $env:LOCALAPPDATA = $tempRoot
    $desktop = Join-Path $tempRoot 'Programs\DockerDesktop\Docker Desktop.exe'
    New-Item -ItemType File -Force -Path $desktop | Out-Null
    $mock = @{ Page = ''; Pending = 0; Browser = 0; Native = 0; Helper = 0; Choices = 0; MarkedChoice = $false }
    function Invoke-WebRequest($Uri) {
        if ($Uri -ne 'http://127.0.0.1:18080/accounts/login/') { throw 'Unexpected probe.' }
        if ($mock.Pending) { $mock.Pending--; throw 'Still starting.' }
        if (!$mock.Page) { throw 'No listener.' }
        [pscustomobject]@{ Content = $mock.Page }
    }
    function Start-Process($FilePath, $WindowStyle, $ArgumentList) {
        if ($FilePath -eq 'http://127.0.0.1:18080/') { $mock.Browser++ }
        elseif ($FilePath -eq $desktop -and $WindowStyle -eq 'Hidden') { $env:DOCKER_INFO_MODE = 'linux' }
        elseif ($FilePath -eq 'powershell.exe' -and $WindowStyle -eq 'Hidden' -and $ArgumentList -like "*-WaitForLauncher $PID") { $mock.Helper++ }
        else { throw "Unexpected launch: $FilePath" }
    }
    function Start-Sleep { if ($env:DOCKER_INFO_MODE -ne 'linux') { throw 'Docker Desktop did not start.' } }
    function Read-Host { $mock.Choices++; if ($mock.MarkedChoice) { '1' } else { '2' } }
    Set-Content -LiteralPath (Join-Path $launchers 'start-local.ps1') -Value '
        param([int]$Port)
        if ($Port -ne 18080) { throw "Incorrect native port." }
        $mock.Native++'

    $mock.Page = '<meta name="ticket-portal" content="login">'
    & $open
    $mock.Pending = 1
    & $open -WaitForLauncher $PID
    if ($mock.Browser -ne 2 -or (Get-Content -LiteralPath $dockerLog).Count -ne 2) { throw 'A running portal was not reopened safely.' }
    $mock.Page = '<title>Another app</title>'
    try { & $open; throw 'Unrelated service accepted.' }
    catch { if ($_.Exception.Message -notlike 'Another website*') { throw } }

    $mock.Page = ''
    $env:DOCKER_INFO_MODE = 'unavailable'
    & $open 6>$null
    if ($mock.Browser -ne 3 -or (Get-Content -LiteralPath $dockerLog).Count -ne 4) { throw 'A fresh clone did not start Docker and open the portal.' }
    New-Item -ItemType File -Force -Path '.local/dev-env.ps1' | Out-Null
    & $open
    if ($mock.Native -ne 1 -or $mock.Helper -ne 1) { throw 'A configured native installation was not selected.' }
    New-Item -ItemType File -Force -Path '.portable/portal.env' | Out-Null
    & $open 6>$null
    & $open 6>$null
    if ($mock.Choices -ne 1 -or $mock.Browser -ne 5 -or $mock.Native -ne 1) { throw 'The selected installation was not remembered.' }

    # A marked native state is authoritative even when the application checkout has no legacy .local config.
    Remove-Item -LiteralPath '.local/dev-env.ps1', '.local/open-mode.txt', '.portable/portal.env' -Force -ErrorAction SilentlyContinue
    $state = Join-Path $stateRoot 'Ticket Support System'
    $stateDirectories = @('Database', 'Attachments', 'Configuration', 'Recovery', 'Logs', 'Backups', 'Docker')
    New-Item -ItemType Directory -Force -Path ($stateDirectories | ForEach-Object { Join-Path $state $_ }) | Out-Null
    Set-Content -LiteralPath (Join-Path $tempRoot '.local/state-dir.txt') -Value $state -NoNewline
    foreach ($name in @('portal.env', 'backup-identity.txt', 'backup-recipient.txt')) {
        New-Item -ItemType File -Force -Path (Join-Path $state "Docker/$name") | Out-Null
    }
    $mock.Page = ''
    $mock.MarkedChoice = $true
    $env:DOCKER_INFO_MODE = 'unavailable'
    & $open
    $markedPreference = Join-Path $state 'Configuration/open-mode.txt'
    if ($mock.Native -ne 2 -or $mock.Choices -ne 2 -or !(Test-Path -LiteralPath $markedPreference) -or (Get-Content -LiteralPath $markedPreference -Raw).Trim() -ne 'Native') {
        throw 'Marked native state was not selected or its preference was not persisted in Configuration.'
    }
    $env:EXPECTED_PORTABLE_DIR = (Join-Path $state 'Docker').Replace('\', '/')
    $migrated = Invoke-Launcher 'linux'
    if ($migrated.Code -ne 0 -or !$migrated.Compose) { throw 'Docker did not use the external configuration.' }
    Remove-Item -LiteralPath (Join-Path $state 'Docker/backup-identity.txt')
    Remove-Item -LiteralPath $dockerLog
    # Catch the expected refusal here so a failed child process cannot set the CI step's exit code.
    $failure = $null
    try { & (Join-Path $launchers 'start-portable.ps1') } catch { $failure = $_.Exception.Message }
    if ((Test-Path -LiteralPath $dockerLog) -or $failure -notlike '*recovery keys are missing*') {
        throw 'Docker setup did not reject a missing recovery key before invoking Compose.'
    }

    # A present marker must fail closed; it must not silently route the user to Docker.
    Set-Content -LiteralPath (Join-Path $tempRoot '.local/state-dir.txt') -Value (Join-Path $tempRoot 'missing-state') -NoNewline
    $failure = $null
    try { & $open } catch { $failure = $_.Exception.Message }
    if ($null -eq $failure -or $failure -notmatch 'missing|incomplete|native state') { throw 'A missing marked state was silently accepted.' }
    Write-Output 'Portable startup and one-click opening mock checks passed.'
}
finally {
    Set-Location -LiteralPath $originalLocation.Path
    $env:ProgramFiles = $originalPrograms
    $env:LOCALAPPDATA = $originalLocal
    $env:EXPECTED_PORTABLE_DIR = $originalExpected
    $env:PORTAL_PORT = $originalPort
    $env:Path = $originalPath
    if ($null -eq $originalMode) { Remove-Item Env:DOCKER_INFO_MODE -ErrorAction SilentlyContinue } else { $env:DOCKER_INFO_MODE = $originalMode }
    if ($null -eq $originalLog) { Remove-Item Env:DOCKER_LOG -ErrorAction SilentlyContinue } else { $env:DOCKER_LOG = $originalLog }
    $resolvedTempRoot = [IO.Path]::GetFullPath($tempRoot).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    $resolvedTempParent = [IO.Path]::GetFullPath((Split-Path -Parent $tempRoot)).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if ($resolvedTempRoot.StartsWith($resolvedTempParent, [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $tempRoot)) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
    $resolvedStateRoot = [IO.Path]::GetFullPath($stateRoot).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if ($resolvedStateRoot.StartsWith($resolvedTempParent, [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $stateRoot)) {
        Remove-Item -LiteralPath $stateRoot -Recurse -Force
    }
}
