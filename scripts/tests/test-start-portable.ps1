$ErrorActionPreference = 'Stop'

$sourceRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ('ticket-start-portable-' + [guid]::NewGuid().ToString('N'))
$tempScripts = Join-Path $tempRoot 'scripts'
$launchers = Join-Path $tempRoot 'launchers'
$fakeBin = Join-Path $tempRoot 'bin'
$dockerLog = Join-Path $tempRoot 'compose.log'
New-Item -ItemType Directory -Force -Path $tempScripts,$launchers,$fakeBin | Out-Null
Copy-Item -LiteralPath (Join-Path $sourceRoot 'launchers\start-portable.ps1') -Destination $launchers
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

    Write-Output 'start-portable.ps1 mock checks passed.'
}
finally {
    $env:Path = $originalPath
    if ($null -eq $originalMode) { Remove-Item Env:DOCKER_INFO_MODE -ErrorAction SilentlyContinue } else { $env:DOCKER_INFO_MODE = $originalMode }
    if ($null -eq $originalLog) { Remove-Item Env:DOCKER_LOG -ErrorAction SilentlyContinue } else { $env:DOCKER_LOG = $originalLog }
    $resolvedTempRoot = [IO.Path]::GetFullPath($tempRoot).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    $resolvedTempParent = [IO.Path]::GetFullPath((Split-Path -Parent $tempRoot)).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if ($resolvedTempRoot.StartsWith($resolvedTempParent, [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $tempRoot)) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
