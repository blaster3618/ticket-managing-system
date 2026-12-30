# Run as the original user. Without -Apply, inspect all destinations without writing links.
param(
    [Parameter(Mandatory)][ValidateSet('install','upgrade','repair','uninstall','reconnect','modify')][string]$Action,
    [Parameter(Mandatory)][string]$InstallRoot,
    [switch]$Trial, [switch]$Apply, [switch]$Desktop, [switch]$Startup, [string]$StagedData
)
# Setup can inherit an incompatible module path from PowerShell 7.
$env:PSModulePath = "$PSHOME\Modules"
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if (([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 20 }

function Test-ShortcutPath([string]$Path, [switch]$File) {
    $cursor = $Path
    $exists = $true
    while ($cursor) {
        try {
            $attributes = [IO.File]::GetAttributes($cursor)
            if ($attributes -band [IO.FileAttributes]::ReparsePoint) { exit 13 }
            if ([bool]($attributes -band [IO.FileAttributes]::Directory) -eq ($File -and $cursor -eq $Path)) { exit 13 }
        } catch [IO.FileNotFoundException] { $exists = $false }
          catch [IO.DirectoryNotFoundException] { $exists = $false }
        $cursor = [IO.Path]::GetDirectoryName($cursor)
    }
    return $exists
}

function Get-ShortcutState($Entry) {
    if (!(Test-ShortcutPath $Entry.Path -File)) { return 'missing' }
    $link = $shell.CreateShortcut($Entry.Path)
    $target = $link.TargetPath -eq $powershell
    $directory = $link.WorkingDirectory -eq $InstallRoot
    $arguments = $link.Arguments -eq $Entry.Arguments
    if ($target -and $directory -and $arguments) { return 'valid' }
    if ($target -and $arguments) { return 'repair' }
    # A lost target or argument is repairable only with the original directory and description.
    if ($directory -and $link.Description -eq $Entry.Description -and
        ((!$link.TargetPath -and $arguments) -or ($target -and !$link.Arguments))) { return 'repair' }
    return 'unrelated'
}

try {
    if ($InstallRoot -notmatch '^[A-Za-z]:\\' -or [IO.Path]::GetFullPath($InstallRoot) -ne $InstallRoot) { exit 11 }
    $product = [IO.Path]::GetFileName($InstallRoot)
    if ($product -notin @('Ticket Support System','Ticket Support System - Imported')) { exit 11 }
    if ($Trial) {
        $base = [IO.Path]::GetDirectoryName([IO.Path]::GetDirectoryName($InstallRoot))
        if ([IO.Path]::GetFileName($base) -cnotmatch '^TSS-Trial-[a-f0-9]{12}$' -or
            $InstallRoot -ne "$base\Program Files\$product" -or !(Test-ShortcutPath $base)) { exit 11 }
        $menu = "$base\Shell\Programs"
        $desk = "$base\Shell\Desktop"
        $login = "$base\Shell\Startup"
    } else {
        $programs = [Environment]::GetFolderPath('ProgramFiles')
        if (!$programs -or $InstallRoot -ne "$programs\$product") { exit 11 }
        $menu = [Environment]::GetFolderPath('Programs')
        $desk = [Environment]::GetFolderPath('DesktopDirectory')
        $login = [Environment]::GetFolderPath('Startup')
    }
    $installed = Test-ShortcutPath $InstallRoot
    $install = $Action -eq 'install'
    if ($Startup -and $Action -ne 'modify' -and (!$install -or $product -ne 'Ticket Support System')) { exit 11 }
    if ($StagedData -and (!$install -or !$Apply)) { exit 11 }
    if ($install) {
        $parent = if ($Trial) { "$base\ProgramData" } else { [Environment]::GetFolderPath('CommonApplicationData') }
        if (!$parent) { exit 14 }
        $state = Join-Path $parent $product
        if (Test-ShortcutPath $state) { exit 12 }
        # The same original-user check runs before extraction, provisioning and publication.
        if ($product -eq 'Ticket Support System') {
            if (!$desk) { exit 14 }
            $source = Join-Path $desk $product
            foreach ($marker in @('state-dir.txt','dev-env.ps1','pgdata\PG_VERSION',
                                   'user-runtime\.local\dev-env.ps1','user-runtime\.local\pgdata\PG_VERSION')) {
                if (Test-Path -LiteralPath "$source\.local\$marker") { exit 23 }
            }
            if (Test-Path -LiteralPath "$source\.portable") { exit 24 }
        }
        if ($Apply -and (!$installed -or !$StagedData -or [IO.Path]::GetDirectoryName($StagedData) -ne $parent -or
            [IO.Path]::GetFileName($StagedData) -cnotmatch '^TSS-New-[a-f0-9]{32}$' -or
            !(Test-ShortcutPath $StagedData))) { exit 11 }
    }
    $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $description = 'Open Ticket Support System on this computer'
    $prefix = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $InstallRoot + '\Launchers\'
    $command = $prefix + 'open.ps1"'
    $remove = $Action -eq 'uninstall'
    $entries = @(
        @{ Folder=$menu; Name=$product; Required=!$remove; Arguments=$command }
        @{ Folder=$menu; Name="Uninstall $product"; Required=!$remove; Arguments=$prefix + 'uninstall.ps1"'
           Description="Uninstall $product and keep all data" }
        @{ Folder=$desk; Name=$product; Required=(!$remove -and $Desktop); Arguments=$command }
        @{ Folder=$login; Name="Start $product"; Required=$Startup; Arguments=$command + ' -Background' }
    )
    $shell = New-Object -ComObject WScript.Shell
    $pending = @()
    foreach ($entry in $entries) {
        if (!$entry.Description) { $entry.Description = $description }
        if (($install -or $Action -eq 'reconnect') -and !$entry.Required) { continue }
        if (!$entry.Folder -or (!$Trial -and !(Test-ShortcutPath $entry.Folder))) {
            if ($entry.Required) { exit 14 }
            continue
        }
        $entry.Path = Join-Path $entry.Folder ($entry.Name + '.lnk')
        if ($install) {
            if (Test-ShortcutPath $entry.Path -File) { exit 15 }
            $entry.State = 'missing'
        } else { $entry.State = Get-ShortcutState $entry }
        if ($Action -eq 'reconnect' -and $entry.State -notin @('missing','valid')) { exit 15 }
        if ($entry.State -eq 'unrelated') {
            if ($entry.Required) { exit 15 }
            continue
        }
        if ($entry.State -eq 'missing' -and !$entry.Required) { continue }
        $entry.Remove = $remove -or ($Action -eq 'modify' -and $entry.Folder -eq $login -and !$Startup)
        if (!$entry.Remove -and $entry.State -eq 'valid') { continue }
        if ($entry.State -ne 'missing') {
            if ([IO.File]::GetAttributes($entry.Path) -band [IO.FileAttributes]::ReadOnly) { exit 22 }
            $entry.Backup = Join-Path $entry.Folder ('TSS-' + [guid]::NewGuid().ToString('N') + '.tmp')
            if (Test-ShortcutPath $entry.Backup -File) { exit 15 }
        }
        $pending += $entry
    }
    if (!$Apply) { exit 0 }
    # Hold each old link beside its destination until the whole set succeeds.
    $changed = [Collections.Stack]::new()
    $complete = $false
    try {
        foreach ($entry in $pending) {
            if ((Get-ShortcutState $entry) -ne $entry.State) { exit 15 }
            if ($entry.Remove) {
                [IO.File]::Move($entry.Path,$entry.Backup)
                $changed.Push($entry)
                continue
            }
            if ($Trial) { [void][IO.Directory]::CreateDirectory($entry.Folder) }
            if (!(Test-ShortcutPath $entry.Folder)) { exit 14 }
            $temp = Join-Path $entry.Folder ('TSS-' + [guid]::NewGuid().ToString('N') + '.lnk')
            if (Test-ShortcutPath $temp -File) { exit 15 }
            try {
                $link = $shell.CreateShortcut($temp)
                $link.TargetPath = $powershell
                $link.Arguments = $entry.Arguments
                $link.IconLocation = "$env:SystemRoot\System32\shell32.dll,220"
                $link.Description = $entry.Description
                $link.WorkingDirectory = $InstallRoot
                $link.Save()
                if ((Get-ShortcutState @{ Path=$temp; Arguments=$entry.Arguments }) -ne 'valid') { exit 22 }
                $entry.CreatedHash = (Get-FileHash -LiteralPath $temp -Algorithm SHA256).Hash
                if (!$entry.CreatedHash) { exit 22 }
                if ($entry.State -eq 'missing') { [IO.File]::Move($temp,$entry.Path) }
                elseif ((Get-ShortcutState $entry) -eq 'repair') { [IO.File]::Replace($temp,$entry.Path,$entry.Backup) }
                else { exit 15 }
                $changed.Push($entry)
            } finally {
                if (Test-ShortcutPath $temp -File) { [IO.File]::Delete($temp) }
            }
        }
        # A same-volume move never replaces a racing data folder. A failure also rolls back the links.
        if ($install) { [IO.Directory]::Move($StagedData,$state) }
        $complete = $true
    } finally {
        foreach ($entry in $changed) {
            try {
                if ($complete) {
                    if ($entry.Backup) { [IO.File]::Delete($entry.Backup) }
                } elseif ($entry.Remove) {
                    if (!(Test-ShortcutPath $entry.Path -File)) { [IO.File]::Move($entry.Backup,$entry.Path) }
                } elseif ((Get-ShortcutState $entry) -eq 'valid' -and
                          (Get-FileHash -LiteralPath $entry.Path -Algorithm SHA256).Hash -eq $entry.CreatedHash) {
                    if ($entry.Backup) { [IO.File]::Replace($entry.Backup,$entry.Path,[NullString]::Value) }
                    else { [IO.File]::Delete($entry.Path) }
                }
            } catch {
                # Keep the old .tmp link for recovery if a folder is locked, then try the remaining links.
                continue
            }
        }
    }
} catch { exit 22 }
exit 0
