# Exercise Windows' real task definition builders without registering a task or binding a LAN port.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$helper = Join-Path $root 'deploy\windows\installer\src\boot-task.ps1'
# Loading a CIM module can replace same-name functions. Redirect the four scheduler operations
# before parsing the test copy so a module import can never publish a real task.
$source = Get-Content -LiteralPath $helper -Raw
$source = $source -replace '\b(Get|Register|Enable|Unregister)-ScheduledTask\b', '$1-SimulatedTask'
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
    & $helper -Portal $portal -Action Enable
    if ($script:task.TaskName -ne "$product - Windows boot" -or
        $script:task.Actions[0].WorkingDirectory -ne $directory -or
        !$script:task.Actions[0].Arguments.EndsWith('"' + $directory + '\Launchers\start-local.ps1"')) {
        throw 'Wrong portal launcher.'
    }
    & $helper -Portal $portal -Action Enable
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
Write-Host 'PASS Windows boot tasks, trusted LAN selection and local fallback for missing or invalid Preferences'
