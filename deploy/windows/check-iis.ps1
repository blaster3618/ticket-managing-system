# Local, read-only checks. Report fixed labels only, even on IIS or certificate errors.
param(
    [Parameter(Mandatory)][string]$SiteName,
    [Parameter(Mandatory)][string]$HostName,
    [Parameter(Mandatory)][string]$SiteRoot,
    [Parameter(Mandatory)][string]$StaticRoot
)
$ErrorActionPreference = 'Stop'

function Get-PortalIisManager {
    Add-Type -Path "$env:SystemRoot\System32\inetsrv\Microsoft.Web.Administration.dll"
    [Microsoft.Web.Administration.ServerManager]::new()
}

function Get-PortalCertificate($Binding) {
    $store = [Security.Cryptography.X509Certificates.X509Store]::new($Binding.CertificateStoreName, 'LocalMachine')
    try {
        $store.Open('ReadOnly, OpenExistingOnly')
        $hash = [BitConverter]::ToString($Binding.CertificateHash).Replace('-', '')
        $store.Certificates.Find('FindByThumbprint', $hash, $false) | Select-Object -First 1
    } finally { $store.Close() }
}

function Get-PortalLocalPath([string]$Path) {
    $path = [Environment]::ExpandEnvironmentVariables($Path)
    if ($path -notmatch '^[A-Za-z]:[\\/]') { throw 'Invalid local path.' }
    [IO.Path]::GetFullPath($path).TrimEnd('\')
}

$manager = $null
$check = 'Local IIS and dedicated site'
try {
    $manager = Get-PortalIisManager
    $site = $manager.Sites[$SiteName]
    if (!$site -or $site.Applications.Count -ne 1 -or !$site.Applications['/']) { throw }
    Write-Output "PASS $check"

    $check = 'Single HTTPS binding with the requested hostname, SNI and port 443'
    $binding = $site.Bindings[0]
    if ($site.Bindings.Count -ne 1 -or $binding.Protocol -ne 'https' -or
        !($binding.SslFlags -band 1) -or !$binding.BindingInformation.EndsWith(":443:$HostName", 'OrdinalIgnoreCase')) { throw }
    Write-Output "PASS $check"

    $check = 'Dedicated root and static directory mappings'
    $dirs = $site.Applications['/'].VirtualDirectories
    $expected = Get-PortalLocalPath $SiteRoot
    $assets = Get-PortalLocalPath $StaticRoot
    if ($dirs.Count -ne 2 -or $expected -eq $assets -or
        (Get-PortalLocalPath $dirs['/'].PhysicalPath) -ne $expected -or
        (Get-PortalLocalPath $dirs['/static'].PhysicalPath) -ne $assets) { throw }
    Write-Output "PASS $check"

    $check = 'ARR proxy and URL Rewrite modules'
    $config = $manager.GetApplicationHostConfiguration()
    $modules = $config.GetSection('system.webServer/modules', $SiteName).GetCollection() | ForEach-Object { $_['name'] }
    if ($modules -notcontains 'RewriteModule' -or $modules -notcontains 'ApplicationRequestRouting' -or
        !$config.GetSection('system.webServer/proxy')['enabled']) { throw }
    Write-Output "PASS $check"

    $check = 'Allowed forwarding variables'
    $allowed = $config.GetSection('system.webServer/rewrite/allowedServerVariables', $SiteName).GetCollection() |
        ForEach-Object { $_['name'] }
    foreach ($key in 'HTTP_X_FORWARDED_PROTO', 'HTTP_X_FORWARDED_HOST', 'HTTP_X_FORWARDED_FOR') {
        if ($allowed -notcontains $key) { throw }
    }
    Write-Output "PASS $check"

    $check = 'Bound local certificate dates and private key'
    $certificate = Get-PortalCertificate $binding
    $now = Get-Date
    if (!$certificate.HasPrivateKey -or $certificate.NotBefore -gt $now -or $certificate.NotAfter -le $now) { throw }
    Write-Output "PASS $check"
    if ($certificate.NotAfter -le $now.AddDays(30)) { Write-Output 'WARN Certificate expires within 30 days.' }
} catch {
    Write-Output "FAIL $check"
    exit 1
} finally {
    if ($manager) { $manager.Dispose() }
}
exit 0
