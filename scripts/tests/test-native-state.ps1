$ErrorActionPreference = 'Stop'

$sourceRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ('ticket-native-state-' + [guid]::NewGuid().ToString('N'))
$launchers = Join-Path $tempRoot 'launchers'
New-Item -ItemType Directory -Force -Path $launchers | Out-Null
Copy-Item -LiteralPath (Join-Path $sourceRoot 'launchers\native-state.ps1') -Destination $launchers

$originalLocation = Get-Location
try {
    Set-Location -LiteralPath $tempRoot
    . (Join-Path $launchers 'native-state.ps1')

    $project = Join-Path $tempRoot 'portal'
    New-Item -ItemType Directory -Force -Path (Join-Path $project '.local') | Out-Null
    if ($null -ne (Get-NativeStateDirectory -ProjectRoot $project)) {
        throw 'An unmarked checkout did not return a null native state.'
    }

    $state = Join-Path $tempRoot 'ProgramData\Ticket Support System'
    foreach ($name in @('Database', 'Attachments', 'Configuration', 'Recovery', 'Logs', 'Backups')) {
        New-Item -ItemType Directory -Force -Path (Join-Path $state $name) | Out-Null
    }
    Set-Content -LiteralPath (Join-Path $project '.local/state-dir.txt') -Value $state -NoNewline
    $resolved = Get-NativeStateDirectory -ProjectRoot $project
    $expected = (Get-Item -LiteralPath $state).FullName
    if ($resolved -ne $expected) { throw "Native state resolved to '$resolved' instead of '$expected'." }

    Set-Content -LiteralPath (Join-Path $project '.local/state-dir.txt') -Value (Join-Path $tempRoot 'missing-state') -NoNewline
    $failure = $null
    try { Get-NativeStateDirectory -ProjectRoot $project | Out-Null } catch { $failure = $_.Exception.Message }
    if ($null -eq $failure -or $failure -notmatch 'missing') { throw 'Missing state was accepted.' }

    Set-Content -LiteralPath (Join-Path $project '.local/state-dir.txt') -Value $project -NoNewline
    $failure = $null
    try { Get-NativeStateDirectory -ProjectRoot $project | Out-Null } catch { $failure = $_.Exception.Message }
    if ($null -eq $failure -or $failure -notmatch 'separate') { throw 'State overlapping the application was accepted.' }

    $incomplete = Join-Path $tempRoot 'incomplete-state'
    New-Item -ItemType Directory -Force -Path $incomplete | Out-Null
    Set-Content -LiteralPath (Join-Path $project '.local/state-dir.txt') -Value $incomplete -NoNewline
    $failure = $null
    try { Get-NativeStateDirectory -ProjectRoot $project | Out-Null } catch { $failure = $_.Exception.Message }
    if ($null -eq $failure -or $failure -notmatch 'incomplete|required|missing') { throw 'Incomplete state was accepted.' }

    Write-Output 'Native state resolver checks passed.'
}
finally {
    Set-Location -LiteralPath $originalLocation.Path
    $resolvedTempRoot = [IO.Path]::GetFullPath($tempRoot).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    $resolvedTempParent = [IO.Path]::GetFullPath((Split-Path -Parent $tempRoot)).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if ($resolvedTempRoot.StartsWith($resolvedTempParent, [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $tempRoot)) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
