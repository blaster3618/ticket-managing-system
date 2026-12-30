# Portable compiler only. No installer execution, package restore or system-wide changes.
# NuGet catalog (SHA-512): https://api.nuget.org/v3/registration5-gz-semver2/tools.innosetup/6.7.3.json
# Upstream license and publisher: https://jrsoftware.org/inno-setup/downloads
$ErrorActionPreference = 'Stop'
$version = '6.7.3'
$file = "tools.innosetup.$version.nupkg"
$hash = 'rdSE25v0Im6KKD2sH275qceul818uExubvAWG4BbHHuEAwnknapphEuwqOV77F3JunurFXF9vSfZJp7wkuBUxA=='
$publisher = 'E0AB19C8D38CBF9C44709925122A7A02F8C70CB7' # Pyrsys B.V.
$legacy = 'AC7BF9D2A376855B49C08ABF7975C668BE992BF9' # Martijn Laan, compression libraries
$root = Join-Path (Split-Path -Parent $PSScriptRoot) 'work\inno'
foreach ($path in @((Split-Path -Parent $root), $root, "$root\tools", "$root\tools\Languages")) {
    $folder = [IO.Directory]::CreateDirectory($path)
    if ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected build directory' }
}
$archive = Join-Path $root $file
if (!(Test-Path -LiteralPath $archive)) {
    Invoke-WebRequest -UseBasicParsing -Uri "https://api.nuget.org/v3-flatcontainer/tools.innosetup/$version/$file" -OutFile $archive -TimeoutSec 120
}
if ((Get-Item -LiteralPath $archive -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected compiler package' }

Add-Type -AssemblyName System.IO.Compression
$stream = [IO.File]::OpenRead($archive)
$sha = [Security.Cryptography.SHA512]::Create()
try {
    if ([Convert]::ToBase64String($sha.ComputeHash($stream)) -cne $hash) { throw 'Compiler archive checksum mismatch' }
    $stream.Position = 0
    $zip = [IO.Compression.ZipArchive]::new($stream,[IO.Compression.ZipArchiveMode]::Read,$true)
    try {
        foreach ($entry in $zip.Entries) {
            $name = $entry.FullName
            if ($name -notmatch '^(license\.txt|tools/(Languages/)?[^/\\:]+)$' -or
                $name -match '\.\.|unins000|Compil32.exe|ISetup.*chm|isfaq\.url|whatsnew\.htm|ISSigTool.exe') { continue }
            $dest = [IO.Path]::GetFullPath((Join-Path $root $name))
            if (!$dest.StartsWith("$root\",[StringComparison]::OrdinalIgnoreCase)) { throw 'Invalid compiler member' }
            $source = $entry.Open()
            try {
                if (!(Test-Path -LiteralPath $dest)) {
                    $out = [IO.File]::Open($dest,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
                    try { $source.CopyTo($out) } finally { $out.Dispose() }
                } else {
                    if ((Get-Item -LiteralPath $dest -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected compiler member' }
                    if ((Get-FileHash -InputStream $source).Hash -ne (Get-FileHash -LiteralPath $dest).Hash) { throw "Compiler file changed: $name" }
                }
            } finally { $source.Dispose() }
            if ($name -match '\.(exe|dll)$') {
                $sig = Get-AuthenticodeSignature -LiteralPath $dest
                $pin = if ($name -match '/is(bunzip|bzip|unzlib|zlib)\.dll$') { $legacy } else { $publisher }
                if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Thumbprint -ne $pin) { throw "Unexpected compiler signature: $name" }
            }
        }
    } finally { $zip.Dispose() }
} finally {
    $sha.Dispose()
    $stream.Dispose()
}
$compiler = Join-Path $root 'tools\ISCC.exe'
if ((Get-FileHash -LiteralPath $compiler).Hash -ne '0A8757031B33777E4C9CBFFEE40F11A5062B36D25CBE144C1DB73B6102B80AD7') { throw 'Compiler executable mismatch' }
Write-Output $compiler
