param([Parameter(Mandatory)][string]$Config)
& "$PSScriptRoot\update.ps1" -Config $Config -Rollback
