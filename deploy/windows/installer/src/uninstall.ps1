# The Start menu launches the same interactive, backup-first maintenance flow as Setup.
# Setup can inherit an incompatible module path from PowerShell 7.
$env:PSModulePath = "$PSHOME\Modules"
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$title = 'Uninstall Ticket Support System'

function Start-VerifiedSetup([string]$File, [string]$Expected, [string]$Portal) {
    if ($File -notmatch '^[A-Za-z]:\\' -or [IO.Path]::GetExtension($File) -ne '.exe' -or
        [IO.Path]::GetFullPath($File) -ne $File -or ![IO.File]::Exists($File)) { return $false }
    for ($path = $File; $path; $path = [IO.Path]::GetDirectoryName($path)) {
        if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) { return $false }
    }
    # Keep the verified file open without write/delete sharing until Windows starts it.
    $inputFile = [IO.File]::Open($File, 'Open', 'Read', 'Read')
    try {
        if ((Get-FileHash -InputStream $inputFile -Algorithm SHA256).Hash -ne $Expected) { return $false }
        Start-Process -FilePath $File -ArgumentList '/MAINTAIN=uninstall', "/PORTAL=$Portal" -WorkingDirectory $env:SystemRoot
        return $true
    } finally {
        $inputFile.Dispose()
    }
}

try {
    $root = [IO.Path]::GetDirectoryName($PSScriptRoot)
    $standard = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Ticket Support System'
    if ($root -eq $standard) { $portal = 'Standard' }
    elseif ($root -eq "$standard - Imported") { $portal = 'Imported' }
    else { throw 'Unexpected installation' }
    $key = "HKLM:\Software\Ticket Support System\Maintenance\$portal"
    $source = (Get-ItemProperty -LiteralPath $key -Name SetupSource).SetupSource
    if ($source -cnotmatch '^([0-9a-f]{64})\|(.+)$') { throw 'Invalid source' }
    $expected = $Matches[1]
    if (Start-VerifiedSetup $Matches[2] $expected $portal) { exit 0 }
    $picker = [Windows.Forms.OpenFileDialog]::new()
    try {
        $picker.Title = 'Locate the original Ticket Support Setup or matching Uninstall download'
        $picker.Filter = 'Windows installer (*.exe)|*.exe'
        if ($picker.ShowDialog() -ne 'OK') { exit 0 }
        if (Start-VerifiedSetup $picker.FileName $expected $portal) { exit 0 }
    } finally {
        $picker.Dispose()
    }
} catch [ComponentModel.Win32Exception] {
    if ($_.Exception.NativeErrorCode -eq 1223) { exit 0 }
} catch {
    # Show a recovery step even if the original download or its reference is unavailable.
}
[void][Windows.Forms.MessageBox]::Show(
    'Windows could not open the verified installer for this portal. Download the matching Ticket Support Uninstall executable and run it directly. No files were removed.',
    $title, 'OK', 'Warning')
exit 1
