# Build only. Never execute the installer or turn a CI build into an approved release.
param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
function Invoke-BuildPython {
    & $Python -B @args
    if ($LASTEXITCODE -ne 0) { throw "Failed build step $($args[0])" }
}

Push-Location -LiteralPath $PSScriptRoot
try {
    $commit = git rev-parse HEAD
    if ($LASTEXITCODE -or $commit -cnotmatch '^[a-f0-9]{40}$') { throw 'A Git checkout is required.' }
    if ($env:GITHUB_ACTIONS -eq 'true' -and $commit -cne $env:GITHUB_SHA) { throw 'Wrong build commit.' }
    $changes = git status --porcelain --untracked-files=normal
    if ($LASTEXITCODE -or $changes) { throw 'Build from a clean Git clone.' }
    foreach ($name in 'bundle/dist','bundle/work','bundle/payload','inputs','work','dist') {
        if (Test-Path -LiteralPath $name) { throw "Use a fresh clone. Found $name." }
    }
    Invoke-BuildPython -c 'import sys; assert sys.version_info[:2] == (3, 11) and sys.maxsize > 2**32 and __debug__'
    $version = (Get-Content -LiteralPath ../../../VERSION -Raw).Trim()
    if ($version -cnotmatch '^\d+\.\d+\.\d+-preview$' -or
        "AppVersion=$version" -cnotin (Get-Content -LiteralPath src/setup.iss)) { throw 'Preview version mismatch.' }
    New-Item -ItemType Directory -Path bundle/dist,dist | Out-Null
    Invoke-BuildPython bundle/application.py ../../..
    Invoke-BuildPython bundle/python_runtime.py
    Invoke-BuildPython bundle/postgres.py
    Invoke-BuildPython bundle/package.py ../../..
    # This runs only the unpacked application against temporary synthetic data.
    Invoke-BuildPython bundle/smoke.py ba1dd3190b2db604c1830040df3cc8c8e0bea55caf2dfb48d0eb05ba803d7d24
    Invoke-BuildPython src/keybuild.py
    $compiler = & .\src\compiler.ps1
    Invoke-BuildPython src/stage.py bundle/dist/TicketSupport-Phase3A-e045dd5-win-x64.zip
    Invoke-BuildPython src/privacy.py --ci-inputs
    & $compiler /Q .\src\setup.iss
    if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
    Invoke-BuildPython src/privacy.py --ci-candidate
    Invoke-BuildPython src/preview.py $commit
} finally {
    Pop-Location
}
