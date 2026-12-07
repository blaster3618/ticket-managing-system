function Get-PortalLanAddresses {
    Get-NetIPConfiguration | Where-Object {
        $_.NetAdapter.Status -eq 'Up' -and $_.NetAdapter.HardwareInterface -and $_.IPv4DefaultGateway -and $_.IPv4Address
    } | ForEach-Object { $_.IPv4Address.IPAddress } | Where-Object {
        $_ -and $_ -notmatch '^(127\.|169\.254\.)'
    } | Sort-Object -Unique
}
