function Test-NativeReparsePoint {
    param([Parameter(Mandatory)][IO.FileSystemInfo]$Item)
    return (($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)
}

function Test-NativePathWithin {
    param(
        [Parameter(Mandatory)][string]$Child,
        [Parameter(Mandatory)][string]$Parent
    )
    $childPath = [IO.Path]::GetFullPath($Child).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    $parentPath = [IO.Path]::GetFullPath($Parent).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    if ($childPath.Equals($parentPath, [StringComparison]::OrdinalIgnoreCase)) { return $true }
    return $childPath.StartsWith($parentPath + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
}

function Get-NativeStateDirectory {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string]$ProjectRoot)

    $project = Get-Item -LiteralPath $ProjectRoot -Force -ErrorAction Stop
    if (!$project.PSIsContainer) { throw 'The application path is not a directory.' }
    if (Test-NativeReparsePoint -Item $project) { throw 'The application path must not be a redirected directory.' }

    $portalRoot = $project.FullName
    $localRoot = Join-Path $portalRoot '.local'
    $markerPath = Join-Path $localRoot 'state-dir.txt'
    if (!(Test-Path -LiteralPath $localRoot -PathType Container)) { return $null }
    try {
        $marker = Get-Item -LiteralPath $markerPath -Force -ErrorAction Stop
    } catch [System.Management.Automation.ItemNotFoundException] {
        return $null
    } catch {
        throw 'The native state marker could not be read.'
    }
    if ($marker.PSIsContainer) { throw 'The native state marker must be a regular file.' }
    if (Test-NativeReparsePoint -Item $marker) { throw 'The native state marker must not be redirected.' }
    $localItem = Get-Item -LiteralPath $localRoot -Force -ErrorAction Stop
    if (Test-NativeReparsePoint -Item $localItem) { throw 'The application .local directory must not be redirected.' }

    $lines = [IO.File]::ReadAllLines($marker.FullName)
    if ($lines.Count -ne 1 -or $lines[0] -ne $lines[0].Trim() -or [string]::IsNullOrWhiteSpace($lines[0])) {
        throw 'The native state marker must contain exactly one path line.'
    }
    $value = $lines[0]
    if ($value.Length -gt 4096) { throw 'The native state marker must contain one absolute path.' }
    if ($value -notmatch '^(?:[A-Za-z]:[\\/]|\\\\)') {
        throw 'The native state marker must contain an absolute Windows path.'
    }

    try {
        $state = Get-Item -LiteralPath $value -Force -ErrorAction Stop
    } catch {
        throw 'The native state directory is missing. Restore it before starting the portal.'
    }
    if (!$state.PSIsContainer) { throw 'The native state path is not a directory.' }
    if (Test-NativeReparsePoint -Item $state) { throw 'The native state directory must not be redirected.' }

    $statePath = [IO.Path]::GetFullPath($state.FullName)
    $markerPathText = $value.Replace([IO.Path]::AltDirectorySeparatorChar, [IO.Path]::DirectorySeparatorChar).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $statePathText = $statePath.TrimEnd([IO.Path]::DirectorySeparatorChar)
    if (!$markerPathText.Equals($statePathText, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'The native state marker must contain the canonical absolute path.'
    }
    if ((Test-NativePathWithin -Child $statePath -Parent $portalRoot) -or (Test-NativePathWithin -Child $portalRoot -Parent $statePath)) {
        throw 'The native state directory must be separate from the application directory.'
    }

    $parentPath = $statePath
    while ($true) {
        $parentItem = Get-Item -LiteralPath $parentPath -Force -ErrorAction Stop
        if (Test-NativeReparsePoint -Item $parentItem) { throw 'The native state directory and its parents must not be redirected.' }
        $nextParent = Split-Path -Path $parentPath -Parent
        if ([string]::IsNullOrEmpty($nextParent) -or $nextParent.Equals($parentPath, [StringComparison]::OrdinalIgnoreCase)) { break }
        $parentPath = $nextParent
    }

    foreach ($name in @('Database', 'Attachments', 'Configuration', 'Recovery', 'Logs', 'Backups')) {
        $required = Join-Path $statePath $name
        try {
            $item = Get-Item -LiteralPath $required -Force -ErrorAction Stop
        } catch {
            throw "The native state directory is incomplete; required folder '$name' is missing."
        }
        if (!$item.PSIsContainer) { throw "The native state folder '$name' is not a directory." }
        if (Test-NativeReparsePoint -Item $item) { throw "The native state folder '$name' must not be redirected." }
    }
    $docker = Join-Path $statePath 'Docker'
    if (Test-Path -LiteralPath $docker) {
        $dockerItem = Get-Item -LiteralPath $docker -Force -ErrorAction Stop
        if (!$dockerItem.PSIsContainer -or (Test-NativeReparsePoint -Item $dockerItem)) {
            throw 'The optional native Docker folder must be a regular directory.'
        }
    }
    return $statePath
}
