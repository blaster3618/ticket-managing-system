# Exercise the diagnostic with synthetic IIS objects. Replace both host readers before running any code.
$ErrorActionPreference = 'Stop'
$source = Get-Content -LiteralPath "$PSScriptRoot\..\..\deploy\windows\check-iis.ps1" -Raw
$readers = @'
function Get-PortalIisManager { return $mockManager }
function Get-PortalCertificate($Binding) { return $mockCert }

'@
$source = $source -replace '(?s)function Get-PortalIisManager .*?(?=function Get-PortalLocalPath)', $readers
if ($source -match 'Add-Type|Microsoft.Web.Administration|X509Store|Cert:|CommitChanges' -or
    $source -notmatch 'return \$mockManager' -or $source -notmatch 'return \$mockCert') {
    throw 'Unsafe IIS test copy.'
}
$script = [ScriptBlock]::Create(($source -replace 'exit (\d)', 'return "EXIT $1"'))

$siteRoot = 'C:\Private Test\site'
$staticRoot = 'C:\Private Test\data\staticfiles'
$binding = @{Protocol='https'; BindingInformation='*:443:private.invalid'; SslFlags=1}
$dirs = @{'/' = @{PhysicalPath=$siteRoot}; '/static' = @{PhysicalPath=$staticRoot}}
$site = @{ Applications=@{'/' = @{VirtualDirectories=$dirs}}; Bindings=@($binding) }
$mockManager = [PSCustomObject]@{Sites=@{Test=$site}}
$mockManager | Add-Member ScriptMethod Dispose {}
$mockManager | Add-Member ScriptMethod GetApplicationHostConfiguration { $mockConfig }
$mockConfig = [PSCustomObject]@{}
$mockConfig | Add-Member ScriptMethod GetSection {
    param($Name, $SiteName)
    if ($Name -eq 'system.webServer/proxy') { return @{enabled=$proxyEnabled} }
    if ($SiteName -ne 'Test') { throw 'Wrong site.' }
    $section = [PSCustomObject]@{Name=$Name}
    $section | Add-Member ScriptMethod GetCollection {
        switch ($this.Name) {
            'system.webServer/modules' { $modules }
            'system.webServer/rewrite/allowedServerVariables' { $allowed }
            default { throw 'Unknown section.' }
        }
    }
    $section
}
$modules = @(@{name='RewriteModule'}, @{name='ApplicationRequestRouting'})
$allowed = @(@{name='HTTP_X_FORWARDED_PROTO'}, @{name='HTTP_X_FORWARDED_HOST'}, @{name='HTTP_X_FORWARDED_FOR'})
$proxyEnabled = $true
$mockCert = @{HasPrivateKey=$true; NotBefore=(Get-Date).AddDays(-2); NotAfter=(Get-Date).AddDays(60)}

function Assert-PortalDiagnostic($Pattern, $ExitCode=1) {
    $lines = & $script -SiteName Test -HostName private.invalid -SiteRoot $siteRoot -StaticRoot $staticRoot
    if ($lines[-1] -ne "EXIT $ExitCode" -or !($lines -match $Pattern) -or $lines -match 'Private Test|private\.invalid|thumbprint') {
        throw "Unexpected result for $Pattern / $ExitCode. Output: $lines"
    }
}

Assert-PortalDiagnostic '^PASS Bound' 0
$mockCert.NotAfter = (Get-Date).AddDays(29)
Assert-PortalDiagnostic '^WARN Certificate' 0
$mockCert.NotAfter = (Get-Date).AddDays(-1)
Assert-PortalDiagnostic '^FAIL Bound'
$allowed = $allowed[0..1]
Assert-PortalDiagnostic '^FAIL Allowed'
$proxyEnabled = $false
Assert-PortalDiagnostic '^FAIL ARR'
$dirs['/static'].PhysicalPath = 'C:\Private Test\other'
Assert-PortalDiagnostic '^FAIL Dedicated'
$binding.SslFlags = 0
Assert-PortalDiagnostic '^FAIL Single'
$binding.SslFlags = 1
$binding.BindingInformation = '*:443:other.invalid'
Assert-PortalDiagnostic '^FAIL Single'
$binding.BindingInformation = '*:443:private.invalid'
$site.Bindings += $binding
Assert-PortalDiagnostic '^FAIL Single'
$site.Applications['/other'] = @{}
Assert-PortalDiagnostic '^FAIL Local'
Write-Output 'Offline IIS checks passed. No IIS instance or certificate store was accessed.'
