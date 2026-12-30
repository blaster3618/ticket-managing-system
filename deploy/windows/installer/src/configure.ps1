# Run as the person who launched Setup. Never reuse an existing data directory.
param(
    [ValidateRange(1024,65535)][int]$Port=8080,
    [switch]$Desktop, [switch]$Startup, [switch]$Trial, [string]$SourceRoot
)
# Setup can inherit an incompatible module path from PowerShell 7.
$env:PSModulePath = "$PSHOME\Modules"
$ErrorActionPreference='Stop'
$root = Split-Path -Parent $PSScriptRoot
$app = Join-Path $root 'Application'
$python = Join-Path $root 'Runtime\Python\python.exe'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if (([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 20 }
$product='Ticket Support System'
if ($SourceRoot) {
    $product += ' - Imported'
    if ($Startup -or [IO.Path]::GetFileName($root) -ne $product) { exit 21 }
} elseif ([IO.Path]::GetFileName($root) -ne $product) { exit 21 }
if ($Trial) {
    $base = Split-Path -Parent (Split-Path -Parent $root)
    if ((Split-Path $base -Leaf) -notmatch '^TSS-Trial-[a-f0-9]{12}$' -or
        $root -ne "$base\Program Files\$product" ) { exit 11 }
    $parent = Join-Path $base 'ProgramData'
    [void][IO.Directory]::CreateDirectory($parent)
} else {
    $parent = [Environment]::GetFolderPath('CommonApplicationData')
    $desk = [Environment]::GetFolderPath('DesktopDirectory')
    foreach ($item in @('.local','.portable')) {
        if (!$SourceRoot -and (Test-Path -LiteralPath (Join-Path $desk "Ticket Support System\$item"))) { exit 12 }
    }
}
$state = Join-Path $parent $product
if ((Test-Path -LiteralPath $state) -or (Test-Path -LiteralPath "$app\.local\state-dir.txt")) { exit 12 }
if ((Get-Item -Force -LiteralPath $parent).Attributes -band [IO.FileAttributes]::ReparsePoint) { exit 13 }
$links = Join-Path $PSScriptRoot 'maintenance_links.ps1'
$linkOptions = @{ Action='install'; InstallRoot=$root; Desktop=$Desktop; Startup=$Startup; Trial=$Trial }
& $links @linkOptions
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$address = [Net.IPAddress]::Loopback
$listen = [Net.Sockets.TcpListener]::new($address,$Port)
try {
    $listen.Server.ExclusiveAddressUse=$true
    $listen.Start()
} catch { exit 16 } finally { $listen.Stop() }

# Create privately from the first byte. Directory.Move fails atomically if the destination exists.
$acl = [Security.AccessControl.DirectorySecurity]::new()
$sid=$identity.User.Value
$acl.SetSecurityDescriptorSddlForm("D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;$sid)")
$tmp = Join-Path $parent ('TSS-New-' + [guid]::NewGuid().ToString('N'))
if ((Test-Path -LiteralPath $tmp) -or [IO.Path]::GetFullPath($state) -ne "$parent\$product") { exit 17 }
$created=[IO.Directory]::CreateDirectory($tmp,$acl)
if ($created.FullName -ne $tmp -or $created.Parent.FullName -ne $parent -or
    ($created.Attributes -band [IO.FileAttributes]::ReparsePoint)) { exit 17 }
$access=Get-Acl -LiteralPath $tmp
$rules=$access.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
if (!$access.AreAccessRulesProtected -or $rules.Count -ne 3 -or
    (Compare-Object @($sid,'S-1-5-18','S-1-5-32-544') @($rules.IdentityReference.Value))) { exit 18 }
Set-Location -LiteralPath $app
$log = Join-Path $tmp 'setup.log'
$ErrorActionPreference='Continue'
if ($SourceRoot) {
    $options=@('--source',$SourceRoot,'--state',$tmp,'--port',"$Port")
    if ($Trial) { $options += '--trial' }
    $messages = & $python -B -u "$PSScriptRoot\import_portal.py" @options 2>&1
} else {
    $messages = & $python -B -u "$PSScriptRoot\provision.py" --state $tmp --port $Port 2>&1
}
$status = $LASTEXITCODE
$ErrorActionPreference='Stop'
$messages | Where-Object { $_.ToString() -match '^(Checking|Generating|Initializing|Creating|Applying|Saving|Fresh portal|Imported portal|Setup failed while) ' } | Set-Content -LiteralPath $log -Encoding UTF8
if ($status -ne 0) { exit 19 }
# Publish the validated, stopped copy only after every requested shortcut succeeds.
& $links @linkOptions -Apply -StagedData $created.FullName
exit $LASTEXITCODE
