[CmdletBinding(DefaultParameterSetName='Update')]
param(
    [Parameter(Mandatory)][string]$Config,
    [Parameter(Mandatory, ParameterSetName='Update')][string]$Release,
    [Parameter(ParameterSetName='Update')][switch]$AllowMigrations,
    [Parameter(Mandatory, ParameterSetName='Rollback')][switch]$Rollback
)
. "$PSScriptRoot\common.ps1"
# Serialize release switches, including across RDP sessions. A crash releases the file handle.
$lock = [IO.File]::Open((Join-Path $privateDir 'update.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try {
    $deployment = Get-PortalDeployment
    if ($Rollback) {
        if (!$deployment.Previous) { throw 'No previous compatible release. Use an isolated restore.' }
        $Release = $deployment.Previous
    }
    $target = (Get-Item -LiteralPath $Release -ErrorAction Stop).FullName
    if ($target -eq $deployment.Active) { throw 'Prepare a separate release directory.' }
    $settings = Invoke-PortalRelease $target describe | ConvertFrom-Json
    if ($settings.state -ne $deployment.State) { throw 'The candidate must use the installed data directory.' }
    $preflight = if ($AllowMigrations) { 'prepare' } else { 'verify' }
    $operation = if ($AllowMigrations) { 'upgrade' } else { 'publish' }
    Invoke-PortalRelease $target $preflight
    Stop-PortalTask $deployment
    Invoke-PortalRelease $deployment.Active backup
    if ($AllowMigrations) {
        # Never roll code back over an unverified migration, even if migration fails partway.
        $deployment.Previous = $null
        Set-PortalDeployment $deployment
    }
    Invoke-PortalRelease $target $operation
    if (!$AllowMigrations) { $deployment.Previous = $deployment.Active }
    $deployment.Active = $target
    Set-PortalDeployment $deployment
    try { Start-PortalTask $deployment }
    catch {
        Stop-PortalTask $deployment
        throw
    }
    Write-Host "Active production release: $target"
} finally { $lock.Dispose() }
