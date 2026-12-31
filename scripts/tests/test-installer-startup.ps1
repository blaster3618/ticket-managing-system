# Exercise Windows' real task definition builders without registering a task or binding a LAN port.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$helper = Join-Path $root 'deploy\windows\installer\src\boot-task.ps1'
# Loading a CIM module can replace same-name functions. Redirect the scheduler operations
# before parsing the test copy so a module import can never publish a real task.
$source = Get-Content -LiteralPath $helper -Raw
$source = $source -replace '\b(Get|Register|Set|Enable|Unregister)-ScheduledTask\b', '$1-SimulatedTask'
if ($source -match '(?<!New)-ScheduledTask\b') { throw 'Unexpected scheduler command.' }
$helper = [scriptblock]::Create($source)
$script:task = $null
function Get-SimulatedTask { param($TaskPath) $script:task }
function Register-SimulatedTask {
    param($TaskName,$TaskPath,$Description,$Action,$Principal,$Trigger,$Settings)
    $owner = $Principal.UserId
    if ($owner -notmatch '^S-1-') {
        $owner = [Security.Principal.NTAccount]::new($owner).Translate([Security.Principal.SecurityIdentifier]).Value
    }
    if ($script:task -or $TaskPath -ne '\' -or $Trigger.CimClass.CimClassName -ne 'MSFT_TaskBootTrigger' -or
        $Principal.LogonType -ne 'S4U' -or $Principal.RunLevel -ne 'Limited' -or
        $owner -ne [Security.Principal.WindowsIdentity]::GetCurrent().User.Value -or
        $Settings.MultipleInstances -ne 'IgnoreNew' -or $Settings.ExecutionTimeLimit -ne 'PT0S') {
        throw 'Unexpected boot task, owner or privileges.'
    }
    $script:task = [pscustomobject]@{
        TaskName=$TaskName; Description=$Description; Actions=@($Action); Principal=$Principal; State='Ready'
    }
}
function Set-SimulatedTask {
    param($TaskName,$TaskPath,$Action)
    if (!$script:task -or $TaskName -ne $script:task.TaskName -or $TaskPath -ne '\' -or $script:updated) {
        throw 'Unexpected task update.'
    }
    $script:updated = $true
    $script:task.Actions = @($Action)
}
function Unregister-SimulatedTask {
    param($InputObject, [switch]$Confirm)
    if ($InputObject -ne $script:task) { throw 'Unexpected task removal.' }
    $script:task = $null
}
function Enable-SimulatedTask { throw 'Unexpected task enable.' }

foreach ($portal in 'Standard','Imported') {
    $product = 'Ticket Support System'
    if ($portal -eq 'Imported') { $product += ' - Imported' }
    $directory = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) $product
    $script:updated = $false
    $shell = "$PSHOME\powershell.exe"
    $runner = Join-Path ([Environment]::SystemDirectory) 'runas.exe'
    $direct = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' +
        $directory + '\Launchers\start-local.ps1"'
    $basic = '/trustlevel:0x20000 "\"' + $shell + '\" -NoProfile -NonInteractive -WindowStyle Hidden ' +
        '-ExecutionPolicy RemoteSigned -File \"' + $directory + '\Launchers\start-local.ps1' + '\"' + '"'
    & $helper -Portal $portal -Action Enable
    if ($script:task.TaskName -ne "$product - Windows boot" -or
        $script:task.Actions[0].WorkingDirectory -ne $directory -or
        $script:task.Actions[0].Execute -ne $runner -or $script:task.Actions[0].Arguments -cne $basic) {
        throw 'Expected the Basic User action for this installed portal.'
    }
    & $helper -Portal $portal -Action Enable
    if ($script:updated) { throw 'Rewrote a current task.' }
    $script:task.Actions = @(New-ScheduledTaskAction -Execute $shell -Argument $direct -WorkingDirectory $directory)
    $null = & $helper -Portal $portal -Action Check
    if ($script:updated) { throw 'Check modified a legacy task.' }
    & $helper -Portal $portal -Action Enable
    if (!$script:updated -or $script:task.Actions[0].Execute -ne $runner -or
        $script:task.Actions[0].Arguments -cne $basic) { throw 'Did not migrate the direct action.' }
    $script:task.Actions[0].Arguments = $basic + ' -Lan'
    try {
        & $helper -Portal $portal -Action Enable
        throw 'Unexpected action accepted.'
    } catch {
        if ($_.Exception.Message -notlike 'An unrelated task*') { throw }
    }
    $script:task.Actions[0].Arguments = $basic
    $script:task.Description = 'Unrelated task'
    try {
        & $helper -Portal $portal -Action Disable
        throw 'Task collision accepted.'
    } catch {
        if ($_.Exception.Message -notlike 'An unrelated task*') { throw }
    }
    $script:task.Description = "Start $product before sign-in (managed by Ticket Support Setup)."
    & $helper -Portal $portal -Action Disable
    if ($script:task) { throw 'Owned task was retained.' }
}

. (Join-Path $root 'scripts\lan-addresses.ps1')
function Get-NetIPAddress {
    param($IPAddress)
    if ($IPAddress -ne '192.168.1.51') { [pscustomobject]@{ InterfaceIndex=5 } }
}
function Get-NetConnectionProfile { [pscustomobject]@{ NetworkCategory=$script:category } }
foreach ($script:category in 'Private','DomainAuthenticated','Public') {
    if ((Test-PortalLanAddress '192.168.1.50') -ne ($script:category -ne 'Public')) { throw 'Wrong network profile.' }
    foreach ($ip in '192.168.1.51','127.0.0.1','0.0.0.0','8.8.8.8','10.0.0.1:8080','::1') {
        if (Test-PortalLanAddress $ip) { throw "Unexpected LAN address $ip" }
    }
}
. (Join-Path $root 'deploy\windows\installer\src\installed-access.ps1')
function Get-ItemPropertyValue {
    param($LiteralPath,$Name)
    if ($LiteralPath -ne "HKLM:\Software\Ticket Support System\Maintenance\$script:slot" -or $Name -ne 'Preferences') {
        throw 'The launcher is reading a different setting from Setup.'
    }
    if ($script:saved -is [Exception]) { throw $script:saved }
    return ,$script:saved
}
$script:category = 'Private'
foreach ($script:slot in 'Standard','Imported') {
    $folder = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Ticket Support System'
    if ($script:slot -eq 'Imported') { $folder += ' - Imported' }
    $script:saved = '2|192.168.1.50'
    if ((Get-InstalledLanAddress $folder) -ne '192.168.1.50') { throw 'Missing reserved IP.' }
    if (Get-InstalledLanAddress "$folder - Maintenance") { throw 'Staged setup must stay local.' }
    foreach ($script:saved in @(
        [System.Management.Automation.PSArgumentException]::new('Property Preferences does not exist.'),
        [UnauthorizedAccessException]::new('Cannot read this registry key.'),
        $null, '', '0|', '1|', '2|', 'invalid', '3|192.168.1.50', ('1|192.168.1.50' + [char]10),
        [string[]]@('1|192.168.1.50', '2|192.168.1.50')
    )) {
        if (@(Get-InstalledLanAddress $folder).Count) { throw 'Invalid or local-only settings enabled LAN.' }
    }
}
# Check the signed-in launcher's session-0 fallback without starting a browser or any server.
$sourceDir = Join-Path $root 'deploy\windows\installer\src'
. (Join-Path $sourceDir 'boot-process.ps1')
if ((Get-PortalImagePath $PID) -ne (Get-Process -Id $PID).Path) { throw 'Process image lookup failed.' }
$tokens = $null
$errors = $null
$tree = [Management.Automation.Language.Parser]::ParseFile("$sourceDir\open.ps1",[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw $errors[0] }
$node = $tree.Find({ param($item)
    $item -is [Management.Automation.Language.FunctionDefinitionAst] -and $item.Name -eq 'Test-BootServer'
}, $true)
$selector = $node.Extent.Text.Replace(". (Join-Path `$PSScriptRoot 'boot-process.ps1')",'')
. ([scriptblock]::Create($selector))
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$python = 'C:\Sample\Runtime\Python\python.exe'
$records = @{}
foreach ($i in 1..4) {
    $records[$i] = [pscustomobject]@{
        ProcessId=$i; ParentProcessId=$i+1; CreationDate=[datetime]::Today.AddSeconds(-$i)
        SessionId=0; Owner=$identity.User.Value; Image=$python
    }
}
$records[4].Image = "$PSHOME\powershell.exe"
function Get-CimInstance($ClassName,$Filter) { $records[[int]$Filter.Split('=')[1]] }
function Invoke-CimMethod($InputObject,$MethodName) { [pscustomobject]@{Sid=$InputObject.Owner} }
function Get-PortalImagePath([int]$ProcessId) { $records[$ProcessId].Image }
if (!(Test-BootServer $records[1] $python)) { throw 'Verified startup chain was rejected.' }
$changes = @{ Owner='other'; SessionId=1; Image='C:\Other\python.exe'; CreationDate=[datetime]::Today }
foreach ($field in $changes.Keys) {
    $saved = $records[2].$field
    $records[2].$field = $changes[$field]
    if (Test-BootServer $records[1] $python) { throw "Mismatched boot worker accepted: $field" }
    $records[2].$field = $saved
}
Write-Host 'PASS Restricted boot, desktop verification, trusted LAN selection and local-only fallback'
