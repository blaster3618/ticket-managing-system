# Installed once beside deployment.json. Only administrators can change either file.
$ErrorActionPreference = 'Stop'
$deployment = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'deployment.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if (Test-Path -LiteralPath (Join-Path $deployment.State 'stop.request')) { exit 0 }
Set-Location -LiteralPath $deployment.Active
$python = Join-Path $deployment.Active '.venv\Scripts\python.exe'
& $python -B -m deploy.windows.production --config $deployment.Config run --parent-pid $PID --installed-state $deployment.State
exit $LASTEXITCODE
