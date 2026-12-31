function Get-InstalledLanAddress([string]$InstallRoot) {
    $standard = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Ticket Support System'
    if ($InstallRoot -eq $standard) { $slot = 'Standard' }
    elseif ($InstallRoot -eq "$standard - Imported") { $slot = 'Imported' }
    else { return }
    $key = "HKLM:\Software\Ticket Support System\Maintenance\$slot"
    try {
        $settings = Get-ItemPropertyValue -LiteralPath $key -Name Preferences -ErrorAction Stop
    } catch {
        # A missing value can throw even with SilentlyContinue in Windows PowerShell.
        return
    }
    if ($settings -isnot [string] -or $settings -notmatch '^[012]\|([0-9.]{7,15})\z') { return }
    $candidate = $Matches[1]
    # DHCP and the Windows network profile may still be starting at boot.
    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    do {
        if (Test-PortalLanAddress $candidate) { return $candidate }
        Start-Sleep -Seconds 3
    } while ([DateTime]::UtcNow -lt $deadline)
    Write-Warning 'Trusted LAN address unavailable. Restart on the trusted network to enable LAN.'
}

function Get-BootStopRequest([string]$Database, [string]$Logs) {
    if ([Diagnostics.Process]::GetCurrentProcess().SessionId -ne 0) { return }
    $lines = [IO.File]::ReadAllLines((Join-Path $Database 'postmaster.pid'))
    if ($lines.Count -lt 4 -or $lines[0] -notmatch '^[1-9]\d*$' -or $lines[2] -notmatch '^[1-9]\d*$' -or
        [IO.Path]::GetFullPath($lines[1]) -ne $Database -or [int]$lines[3] -ne [int]$env:PGPORT) {
        throw 'Cannot identify the boot database.'
    }
    return Join-Path $Logs "stop-boot-$($lines[0])-$($lines[2]).request"
}
