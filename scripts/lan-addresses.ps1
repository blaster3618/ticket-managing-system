param([string]$CheckAddress)

function Get-PortalLanAddresses {
    Get-NetIPConfiguration | Where-Object {
        $_.NetAdapter.Status -eq 'Up' -and $_.NetAdapter.HardwareInterface -and $_.IPv4DefaultGateway -and $_.IPv4Address
    } | ForEach-Object { $_.IPv4Address.IPAddress } | Where-Object {
        $_ -and $_ -notmatch '^(127\.|169\.254\.)'
    } | Sort-Object -Unique
}

function Test-PortalLanAddress([string]$Address) {
    $ip = $null
    if (![Net.IPAddress]::TryParse($Address, [ref]$ip) -or $ip.ToString() -cne $Address -or
        $Address -notmatch '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)') { return $false }
    try {
        $interfaces = @(Get-NetIPAddress -IPAddress $Address -AddressFamily IPv4 -AddressState Preferred -ErrorAction Stop)
        if ($interfaces.Count -ne 1) { return $false }
        $profile = Get-NetConnectionProfile -InterfaceIndex $interfaces[0].InterfaceIndex -ErrorAction Stop
        return $profile.NetworkCategory -in 'Private','DomainAuthenticated'
    } catch { return $false }
}

if ($PSBoundParameters.ContainsKey('CheckAddress')) {
    if (Test-PortalLanAddress $CheckAddress) { exit 0 }
    exit 1
}
