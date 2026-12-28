$ErrorActionPreference = 'Stop'

$sourceRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ('ticket-start-portable-' + [guid]::NewGuid().ToString('N'))
$tempScripts = Join-Path $tempRoot 'scripts'
$launchers = Join-Path $tempRoot 'launchers'
$fakeBin = Join-Path $tempRoot 'bin'
$dockerLog = Join-Path $tempRoot 'compose.log'
New-Item -ItemType Directory -Force -Path $tempScripts,$launchers,$fakeBin | Out-Null
Copy-Item -LiteralPath (Join-Path $sourceRoot 'launchers\start-portable.ps1') -Destination $launchers
Copy-Item -LiteralPath (Join-Path $sourceRoot 'launchers\open-portal.ps1') -Destination $launchers
New-Item -ItemType File -Path (Join-Path $tempRoot 'compose.yaml') | Out-Null
Set-Content -LiteralPath (Join-Path $tempScripts 'lan-addresses.ps1') -Value 'function Get-PortalLanAddresses { @() }'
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
  >>"%DOCKER_LOG%" echo compose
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
$originalLocation = Get-Location
try {
    $env:Path = "$fakeBin;$originalPath"
    $env:DOCKER_LOG = $dockerLog

    function Invoke-Launcher($mode) {
        $env:DOCKER_INFO_MODE = $mode
        if (Test-Path -LiteralPath $dockerLog) { Remove-Item -LiteralPath $dockerLog -Force }
        $output = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $launchers 'start-portable.ps1') 2>&1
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

    $linux = Invoke-Launcher 'linux'
    if ($linux.Code -ne 0 -or -not $linux.Compose -or (Get-Content -LiteralPath $dockerLog).Count -ne 2) {
        throw 'Linux-engine success did not proceed through both Compose commands.'
    }

    # Exercise the double-click entry point without opening a browser, Docker Desktop or a portal.
    $open = Join-Path $launchers 'open-portal.ps1'
    $env:PORTAL_PORT = '18080'
    $env:ProgramFiles = $tempRoot
    $env:LOCALAPPDATA = $tempRoot
    $desktop = Join-Path $tempRoot 'Programs\DockerDesktop\Docker Desktop.exe'
    New-Item -ItemType File -Force -Path $desktop | Out-Null
    $mock = @{ Page = ''; Pending = 0; Browser = 0; Native = 0; Helper = 0; Choices = 0 }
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
    function Read-Host { $mock.Choices++; '2' }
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
    Write-Output 'Portable startup and one-click opening mock checks passed.'
}
finally {
    Set-Location -LiteralPath $originalLocation.Path
    $env:ProgramFiles = $originalPrograms
    $env:LOCALAPPDATA = $originalLocal
    $env:PORTAL_PORT = $originalPort
    $env:Path = $originalPath
    if ($null -eq $originalMode) { Remove-Item Env:DOCKER_INFO_MODE -ErrorAction SilentlyContinue } else { $env:DOCKER_INFO_MODE = $originalMode }
    if ($null -eq $originalLog) { Remove-Item Env:DOCKER_LOG -ErrorAction SilentlyContinue } else { $env:DOCKER_LOG = $originalLog }
    $resolvedTempRoot = [IO.Path]::GetFullPath($tempRoot).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    $resolvedTempParent = [IO.Path]::GetFullPath((Split-Path -Parent $tempRoot)).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if ($resolvedTempRoot.StartsWith($resolvedTempParent, [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $tempRoot)) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
