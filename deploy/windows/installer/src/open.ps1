param([switch]$Background, [ValidateRange(1,2147483647)][int]$VerifyPid, [switch]$LimitedChild)
# Setup can inherit an incompatible module path from PowerShell 7.
$env:PSModulePath = "$PSHOME\Modules"
$ErrorActionPreference='Stop'
try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        # Handle automatic elevation for the built-in Administrator only.
        # Never load state, launch a server or display a private code from this process.
        if ($LimitedChild -or $VerifyPid -or $identity.User.Value -notmatch '^S-1-5-21-(?:\d+-){3}500\z') {
            throw 'Start the portal normally from the Start menu without Run as administrator.'
        }
        $launch = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' +
            $PSCommandPath + '" -LimitedChild'
        if ($Background) { $launch += ' -Background' }
        & "$PSScriptRoot\basic-user.ps1" -Image "$PSHOME\powershell.exe" -Parameters $launch
        if ($LASTEXITCODE -eq 25) { throw 'Windows could not start the portal with limited permissions.' }
        exit $LASTEXITCODE
    }
    . (Join-Path $PSScriptRoot 'native-state.ps1')
    $app = Join-Path (Split-Path -Parent $PSScriptRoot) 'Application'
    $state = Get-NativeStateDirectory -ProjectRoot $app
    if (!$state) { throw 'The installation has no data folder. Check the setup result before starting the portal.' }
    $config = Join-Path $state 'Configuration'
    $port = [int][IO.File]::ReadAllText("$config\web-port.txt")
    if ($port -lt 1024 -or $port -gt 65535) { throw 'The portal port is invalid.' }
    $url = "http://127.0.0.1:$port"
    function Test-BootServer($Service, [string]$Python) {
        # Session 0 can hide command lines. Check the web worker, its host, supervisor and launcher.
        . (Join-Path $PSScriptRoot 'boot-process.ps1')
        $record = $Service
        $childStarted = [DateTime]::MaxValue
        foreach ($image in @($Python, $Python, $Python, "$PSHOME\powershell.exe")) {
            if (!$record -or $record.SessionId -ne 0 -or !$record.CreationDate -or
                $record.CreationDate -gt $childStarted -or
                (Invoke-CimMethod -InputObject $record -MethodName GetOwnerSid).Sid -ne $identity.User.Value -or
                (Get-PortalImagePath $record.ProcessId) -ne $image) { return $false }
            if ($image -eq $Python) {
                $childStarted = $record.CreationDate
                $record = Get-CimInstance Win32_Process -Filter "ProcessId=$($record.ParentProcessId)"
            }
        }
        $current = Get-CimInstance Win32_Process -Filter "ProcessId=$($Service.ProcessId)"
        return $current -and $current.CreationDate -eq $Service.CreationDate
    }
    function Test-PortalReady {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri "$url/accounts/login/" -TimeoutSec 2 -MaximumRedirection 0
        } catch { return $false }
        if ($response.Content -notlike '*name="ticket-portal" content="login"*') {
            throw "Another website is using port $port. Close it and try again."
        }
        $listener = @(Get-NetTCPConnection -State Listen -LocalAddress '127.0.0.1' -LocalPort $port -ErrorAction Stop)
        if ($listener.Count -ne 1) { throw "Cannot verify the local portal on port $port." }
        $processId = [int]$listener[0].OwningProcess
        if ($VerifyPid -and $processId -ne $VerifyPid) { throw 'The verification listener changed.' }
        $expected = Join-Path (Split-Path -Parent $PSScriptRoot) 'Runtime\Python\python.exe'
        $service = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$processId" -ErrorAction Stop
        if ($service -and $service.SessionId -eq 0 -and !$service.CommandLine -and
            (Test-BootServer $service $expected)) { return $true }
        if ((Get-Process -Id $processId -ErrorAction Stop).Path -ne $expected -or
            $service.CommandLine -notmatch (" -m waitress (?:--listen=(?:\d{1,3}\.){3}\d{1,3}:$port )?" +
                "--listen=127\.0\.0\.1:$port config\.pilot_wsgi:application$")) {
            throw "The program on port $port does not belong to this installation."
        }
        return $true
    }
    if ($VerifyPid) {
        # Setup owns this child. Never launch a second portal, a worker or a browser here.
        [Net.WebRequest]::DefaultWebProxy = [Net.GlobalProxySelection]::GetEmptyWebProxy()
        $deadline = [DateTime]::UtcNow.AddSeconds(45)
        $probe = Get-Process -Id $VerifyPid -ErrorAction Stop
        do {
            if ($probe.HasExited -or [DateTime]::UtcNow -gt $deadline) { throw 'Portal startup failed.' }
            $owner = @(Get-NetTCPConnection -State Listen -LocalAddress '127.0.0.1' -LocalPort $port -ErrorAction SilentlyContinue)
            if ($owner.Count) {
                if ($owner.Count -ne 1 -or $owner[0].OwningProcess -ne $VerifyPid) { throw 'Unexpected web listener.' }
                if (Test-PortalReady) { return }
            }
            Start-Sleep -Milliseconds 300
        } while ($true)
    }
    if (!(Test-PortalReady)) {
        $run = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $PSScriptRoot + '\start-local.ps1" -Port ' + $port

        $child = Start-Process -FilePath "$PSHOME\powershell.exe" -ArgumentList $run -WindowStyle Hidden -PassThru
        if ($Background) { return }
        $limit=[DateTime]::UtcNow.AddSeconds(120)
        while (!(Test-PortalReady)) {
            if ($child.HasExited -or [DateTime]::UtcNow -gt $limit) { throw "The portal did not start. See the newest launcher log in $state\Logs." }
            Start-Sleep -Milliseconds 700
        }
    }
    if ($Background) { return }
    $codeFile = Join-Path $config 'first-admin.txt'
    if (Test-Path -LiteralPath $codeFile -PathType Leaf) {
        $page = Invoke-WebRequest -UseBasicParsing -Uri "$url/accounts/login/" -TimeoutSec 5 -MaximumRedirection 0
        if ($page.Content -like '*/accounts/first-admin/*') {
            Add-Type -AssemblyName System.Windows.Forms
            $dialog=[Windows.Forms.Form]::new()
            $dialog.Text='Ticket Support System'
            $dialog.StartPosition='CenterScreen'
            $dialog.AutoScaleMode='Dpi'
            $dialog.FormBorderStyle='FixedDialog'
            $dialog.MaximizeBox=$false
            $dialog.MinimizeBox=$false
            $dialog.ClientSize=[Drawing.Size]::new(464,200)
            $dialog.Font=[Drawing.Font]::new('Segoe UI',10)
            $message=[Windows.Forms.Label]::new()
            $message.SetBounds(22,18,420,65)
            $message.Text="Create your first administrator account. Copy this private one-time code, then paste it into the setup form on this computer."
            $box=[Windows.Forms.TextBox]::new()
            $box.ReadOnly=$true
            $box.SetBounds(22,89,420,30)
            $box.Text=[IO.File]::ReadAllText($codeFile).Trim()
            $box.AccessibleName='One-time setup code'
            $box.SelectAll()
            $button=[Windows.Forms.Button]::new()
            $button.SetBounds(193,139,249,39)
            $button.Text='Copy code and open setup'
            $button.Add_Click({[Windows.Forms.Clipboard]::SetText($box.Text); $dialog.DialogResult='OK'})
            $dialog.Controls.AddRange(@($message,$box,$button))
            $dialog.AcceptButton=$button
            try { $result=$dialog.ShowDialog() } finally { $dialog.Dispose() }
            if ($result -eq 'OK') { Start-Process "$url/accounts/first-admin/" }
            return
        }
    }
    Start-Process "$url/"
} catch {
    if (!$Background -and !$VerifyPid) {
        Add-Type -AssemblyName System.Windows.Forms
        [void][Windows.Forms.MessageBox]::Show($_.Exception.Message,'Ticket Support System','OK','Error')
    }
    exit 1
}
