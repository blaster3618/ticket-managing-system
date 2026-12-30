[Setup]
AppId={{056A34B0-B9BE-481C-B40F-226B76ECF7A5}
AppName=Ticket Support System
AppVersion=0.6.0-preview
AppVerName=Ticket Support System 0.6.0 Preview
VersionInfoVersion=0.6.0.0
VersionInfoDescription=Ticket Support System - Setup and maintenance
VersionInfoProductName=Ticket Support System
DefaultDirName={code:InstallLocation}
DefaultGroupName=Ticket Support System
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyMemo=no
DisableWelcomePage=no
DisableFinishedPage=no
DisableReadyPage=no
UsePreviousAppDir=no
UsePreviousPrivileges=no
UsePreviousTasks=no
UsePreviousLanguage=no
Uninstallable=no
CreateUninstallRegKey=no
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern
SetupMutex=TicketSupportFreshSetup_3B
CloseApplications=no
RestartApplications=no
AllowCancelDuringInstall=no
OutputDir=..\work\compiled
OutputBaseFilename=TicketSupportSetup-0.6.0-preview-x64
Compression=lzma2/fast
SolidCompression=yes
DiskSpanning=no
SetupLogging=no
ChangesEnvironment=no

[Messages]
WelcomeLabel1=Ticket Support System
WelcomeLabel2=Install a new portal, import a native installation, or maintain an installed copy.%n%nFor maintenance, stop the selected portal, workers and PostgreSQL first. Setup will check a private copy and verify an encrypted backup before changing any application files.%n%nCompany data and recovery keys stay in place, including when you uninstall.
FinishedHeadingLabel=Your portal is ready
FinishedLabel=Open Ticket Support System to create your first administrator account. A private setup code will appear on this PC.%n%nKeep a separate secure copy of the backup key in the Recovery folder.

[Tasks]
Name: "desktop"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts"; Check: OfferDesktop
Name: "startup"; Description: "Start the portal in the background when I sign in"; GroupDescription: "Startup"; Flags: unchecked; Check: Fresh

[Files]
Source: "..\work\payload\Launchers\maintenance_links.ps1"; Flags: dontcopy
#include "..\work\files.iss"

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File ""{code:OpenLocation}\Launchers\open.ps1"""; WorkingDir: "{code:OpenLocation}"; Description: "Open Ticket Support System"; Flags: postinstall skipifsilent nowait runasoriginaluser runhidden; Check: ReadyToOpen

[Code]
var
  ModePage, TargetPage: TInputOptionWizardPage;
  SavedFiles: Boolean;
  SourcePage: TInputDirWizardPage;
  PortPage: TInputQueryWizardPage;
  Completed: Boolean;
  Failed: Boolean;

function GetAttrs(Path: String): Cardinal;
  external 'GetFileAttributesW@kernel32.dll stdcall';

function Absent(Path: String): Boolean;
var Err: Integer;
begin
  Result := False;
  if GetAttrs(Path) = $FFFFFFFF then begin
    Err := DLLGetLastError;
    Result := (Err = 2) or (Err = 3);
  end;
end;

function Trial: Boolean;
begin
  Result := not IsAdminInstallMode;
end;

function TrialRoot: String;
begin
  Result := RemoveBackslashUnlessRoot(ExpandConstant('{src}'));
end;

function Operation: String;
begin
  if ModePage = nil then begin
    Result := Lowercase(ExpandConstant('{param:MAINTAIN|}'));
    if Result = '' then begin
      if ExpandConstant('{param:IMPORT|}') <> '' then Result := 'import'
      else Result := 'new';
    end;
  end else case ModePage.SelectedValueIndex of
    1: Result := 'import';
    2: Result := 'upgrade';
    3: Result := 'repair';
    4: Result := 'uninstall';
    5: Result := 'reconnect';
  else Result := 'new';
  end;
end;

function Maintenance: Boolean;
begin
  Result := (Operation = 'upgrade') or (Operation = 'repair') or (Operation = 'uninstall') or (Operation = 'reconnect');
end;

function Importing: Boolean;
begin
  Result := Operation = 'import';
end;

function Fresh: Boolean;
begin
  Result := Operation = 'new';
end;

function OfferDesktop: Boolean;
begin
  Result := Operation <> 'uninstall';
end;

function ImportedTarget: Boolean;
begin
  Result := Importing;
  if Maintenance then begin
    if TargetPage = nil then Result := Lowercase(ExpandConstant('{param:PORTAL|standard}')) = 'imported'
    else Result := TargetPage.SelectedValueIndex = 1;
  end;
end;

function ActivePath: String;
begin
  if Trial then Result := TrialRoot + '\Program Files\Ticket Support System'
  else Result := ExpandConstant('{commonpf64}\Ticket Support System');
  if ImportedTarget then Result := Result + ' - Imported';
end;

function OpenLocation(Param: String): String;
begin
  Result := ActivePath;
end;

function InstallLocation(Param: String): String;
begin
  Result := ActivePath;
  if Maintenance then Result := Result + ' - Maintenance';
end;

function DataLocation: String;
begin
  if Trial then Result := TrialRoot + '\ProgramData\Ticket Support System'
  else Result := ExpandConstant('{commonappdata}\Ticket Support System');
  if ImportedTarget then Result := Result + ' - Imported';
end;

function ReadyToOpen: Boolean;
begin
  Result := Completed and not Trial and (Operation <> 'uninstall');
end;

function HasRemovalBackup(Path: String): Boolean;
var Search: TFindRec;
begin
  Result := FindFirst(Path + '\Backups\maintenance\uninstall-*.age', Search);
  if Result then FindClose(Search);
end;

function Retained(Path: String): Boolean;
begin
  Result := DirExists(Path + '\Database') and FileExists(Path + '\Configuration\dev-env.ps1') and
    FileExists(Path + '\Recovery\backup-identity.txt') and
    HasRemovalBackup(Path);
end;

function CheckTarget: String;
begin
  Result := '';
  if not Absent(InstallLocation('')) or not Absent(ActivePath + ' - Replaced') then
    Result := 'A previous maintenance operation may be incomplete. Preserve all folders for recovery. Setup will not overwrite them.'
  else if Absent(ActivePath) and not Absent(ActivePath + ' - Previous') then
    Result := 'An interrupted upgrade left the previous application folder in place. Preserve it and the original data for recovery.'
  else if Operation = 'reconnect' then begin
    if not Absent(ActivePath) then
      Result := 'An application is already present. Choose Repair or Upgrade instead.'
    else if not Retained(DataLocation) then
      Result := 'No retained portal with an uninstall backup was found at ' + DataLocation + '. Choose the original installation type.'
    else if not Absent(DataLocation + '\Database\postmaster.pid') then
      Result := 'Stop PostgreSQL before reconnecting. Keep the PID file in place.';
  end
  else if not FileExists(ActivePath + '\Manifest.json') then
    Result := 'No supported installation was found at ' + ActivePath + '. For a manual installation, choose Import instead.'
  else if not FileExists(ActivePath + '\Application\.local\state-dir.txt') or
          not DirExists(DataLocation + '\Database') then
    Result := 'The application and data folders could not be matched. Restore the missing marker or data before proceeding.'
  else if not Absent(DataLocation + '\Database\postmaster.pid') then
    Result := 'Stop the selected portal, its workers and PostgreSQL before maintenance. Do not delete the PID file.';
end;

function Existing: String;
begin
  if Maintenance then begin Result := CheckTarget; Exit; end;
  Result := '';
  if not Absent(DataLocation) then
    Result := 'A data folder already exists or cannot be inspected.' + #13#10 + DataLocation
  else if not Absent(InstallLocation('')) then
    Result := 'An application folder already exists or cannot be inspected.' + #13#10 + InstallLocation('')
  else if not Trial and Fresh then begin
    if not Absent(ExpandConstant('{userdesktop}\Ticket Support System\.local')) then
      Result := 'A manual installation was detected on this desktop.'
    else if not Absent(ExpandConstant('{userdesktop}\Ticket Support System\.portable')) then
      Result := 'A portable installation was detected on this desktop.';
  end;
  if Result <> '' then
    Result := Result + #13#10#13#10 + 'Setup cannot replace existing files. For a manual installation, choose Import to make a separate verified copy.';
end;

function InitializeSetup: Boolean;
var Problem, Folder: String;
    I: Integer;
begin
  Result := False;
  { Unprivileged execution is restricted to a silent, isolated validation folder.
    It cannot choose arbitrary installation paths or write real shortcuts. }
  if Trial then begin
    Folder := ExtractFileName(TrialRoot);
    if (ExpandConstant('{param:TRIAL|0}') <> '1') or not WizardSilent or
       (Length(Folder) <> 22) or (Copy(Folder,1,10) <> 'TSS-Trial-') or IsAdmin then Exit;
    for I := 11 to 22 do
      if Pos(Copy(Folder,I,1),'0123456789abcdef') = 0 then Exit;
    if (GetAttrs(TrialRoot) and $400) <> 0 then Exit;
    if not Absent(TrialRoot + '\Program Files') and ((GetAttrs(TrialRoot + '\Program Files') and $400) <> 0) then Exit;
    if not Absent(TrialRoot + '\ProgramData') and ((GetAttrs(TrialRoot + '\ProgramData') and $400) <> 0) then Exit;
    if not Absent(TrialRoot + '\Shell') and ((GetAttrs(TrialRoot + '\Shell') and $400) <> 0) then Exit;
  end else if (ExpandConstant('{param:TRIAL|0}') <> '0') then Exit;
  if not (Fresh or Importing or Maintenance) then Exit;
  if Maintenance and (ExpandConstant('{param:IMPORT|}') <> '') then Exit;
  if Maintenance and (LowerCase(ExpandConstant('{param:PORTAL|standard}')) <> 'standard') and
     (LowerCase(ExpandConstant('{param:PORTAL|standard}')) <> 'imported') then Exit;
  Problem := '';
  if WizardSilent then Problem := Existing;
  if Problem <> '' then begin
    Log(Problem);
    SuppressibleMsgBox(Problem, mbInformation, MB_OK, IDOK);
    Exit;
  end;
  if not FileExists(ExpandConstant('{sys}\vcruntime140.dll')) or
     not FileExists(ExpandConstant('{sys}\msvcp140.dll')) then begin
    SuppressibleMsgBox('Install the Microsoft Visual C++ x64 runtime from Microsoft and run setup again.' + #13#10 +
                       'https://aka.ms/vc14/vc_redist.x64.exe', mbError, MB_OK, IDOK);
    Exit;
  end;
  Result := True;
end;

procedure InitializeWizard;
var Initial: String;
begin
  Initial := Operation;
  ModePage := CreateInputOptionPage(wpWelcome, 'Setup and maintenance', 'Choose an operation',
    'Uninstall keeps your database, attachments, settings, backups and keys. Choose Reconnect after uninstalling to use that data again.',
    True, False);
  ModePage.Add('New installation with an empty database');
  ModePage.Add('Import an existing native portal (PostgreSQL 17)');
  ModePage.Add('Upgrade an older installer-managed portal');
  ModePage.Add('Repair the current installed version');
  ModePage.Add('Uninstall the application and keep all company data');
  ModePage.Add('Reconnect data kept after uninstalling');
  TargetPage := CreateInputOptionPage(ModePage.ID, 'Portal location', 'Select the original installation type',
    'Choose the copy you installed originally. Stop this portal and its PostgreSQL database first. Setup verifies the backup and checks compatibility without changing the live database.', True, False);
  TargetPage.Add('Standard installation');
  TargetPage.Add('Imported installation');
  TargetPage.SelectedValueIndex := 0;
  if LowerCase(ExpandConstant('{param:PORTAL|standard}')) = 'imported' then TargetPage.SelectedValueIndex := 1;
  ModePage.SelectedValueIndex := 0;
  if Initial = 'import' then ModePage.SelectedValueIndex := 1
  else if Initial = 'upgrade' then ModePage.SelectedValueIndex := 2
  else if Initial = 'repair' then ModePage.SelectedValueIndex := 3
  else if Initial = 'uninstall' then ModePage.SelectedValueIndex := 4
  else if Initial = 'reconnect' then ModePage.SelectedValueIndex := 5
  else if not WizardSilent then begin
    if FileExists(ActivePath + '\Manifest.json') then begin
      if LowerCase(GetSHA256OfFile(ActivePath + '\Manifest.json')) = '{#ApprovedManifest}' then ModePage.SelectedValueIndex := 3
      else ModePage.SelectedValueIndex := 2;
    end else if FileExists(ActivePath + ' - Imported\Manifest.json') then begin
      TargetPage.SelectedValueIndex := 1;
      ModePage.SelectedValueIndex := 2;
      if LowerCase(GetSHA256OfFile(ActivePath + '\Manifest.json')) = '{#ApprovedManifest}' then ModePage.SelectedValueIndex := 3;
    end else if Retained(DataLocation) then ModePage.SelectedValueIndex := 5
    else if Retained(DataLocation + ' - Imported') then begin
      TargetPage.SelectedValueIndex := 1;
      ModePage.SelectedValueIndex := 5;
    end else if Existing <> '' then ModePage.SelectedValueIndex := 1;
  end;
  SourcePage := CreateInputDirPage(TargetPage.ID, 'Import existing portal', 'Select the original application folder',
    'Choose a trusted portal folder containing manage.py and .local\state-dir.txt, or its installed parent folder. Stop the portal, its workers and PostgreSQL before continuing. The original will stay in place.',
    False, '');
  SourcePage.Add('Existing application folder');
  SourcePage.Values[0] := ExpandConstant('{param:IMPORT|}');
  if (not WizardSilent) and (SourcePage.Values[0] = '') then begin
    if FileExists(ExpandConstant('{userdesktop}\Ticket Support System\.local\state-dir.txt')) then
      SourcePage.Values[0] := ExpandConstant('{userdesktop}\Ticket Support System')
    else if FileExists(ExpandConstant('{commonpf64}\Ticket Support System\Application\.local\state-dir.txt')) then
      SourcePage.Values[0] := ExpandConstant('{commonpf64}\Ticket Support System');
  end;
  PortPage := CreateInputQueryPage(SourcePage.ID, 'Portal address', 'Choose a port on this computer',
    'Keep 8080 unless another program uses it. This preview keeps the portal and PostgreSQL private to this PC.');
  PortPage.Add('Web port (1024 to 65535)', False);
  PortPage.Values[0] := ExpandConstant('{param:PORT|8080}');
  PortPage.Edits[0].MaxLength := 5;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := ((PageID = SourcePage.ID) and not Importing) or
    ((PageID = TargetPage.ID) and not Maintenance) or ((PageID = PortPage.ID) and Maintenance);
end;

function SourceFolder: String;
begin
  Result := RemoveBackslashUnlessRoot(Trim(SourcePage.Values[0]));
end;

function ValidSource: Boolean;
var S: String;
begin
  S := SourceFolder;
  Result := False;
  if (Length(S) < 4) or (Copy(S,2,2) <> ':\') or (Pos('"',S) > 0) or
      (Pos(#13,S) > 0) or (Pos(#10,S) > 0) then Exit;
  if Trial and (CompareText(S, TrialRoot + '\Program Files\Ticket Support System') <> 0) and
     (CompareText(S, TrialRoot + '\Native') <> 0) then Exit;
  Result := FileExists(S + '\.local\state-dir.txt') or FileExists(S + '\Application\.local\state-dir.txt');
end;

function WebPort: Integer;
begin
  Result := StrToIntDef(Trim(PortPage.Values[0]),0);
  if (Result < 1024) or (Result > 65535) or (IntToStr(Result) <> Trim(PortPage.Values[0])) then
    Result := 0;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if ((CurPageID = ModePage.ID) and not Maintenance) or ((CurPageID = TargetPage.ID) and Maintenance) then begin
    WizardForm.DirEdit.Text := InstallLocation('');
    if Existing <> '' then begin
      SuppressibleMsgBox(Existing, mbError, MB_OK, IDOK);
      Result := False; Exit;
    end;
  end;
  if (CurPageID = SourcePage.ID) and Importing and not ValidSource then begin
    SuppressibleMsgBox('Select an existing native application with its state-dir.txt marker. Docker and external databases cannot be imported.', mbError, MB_OK, IDOK);
    Result := False; Exit;
  end;
  if (CurPageID = PortPage.ID) and (WebPort = 0) then begin
    SuppressibleMsgBox('Enter a port number from 1024 to 65535.', mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

function UpdateReadyMemo(Space, NewLine, InfoUser, InfoDir, InfoType, InfoComponents, InfoGroup, InfoTasks: String): String;
begin
  if Maintenance then begin
    Result := 'Operation  ' + UpperCase(Operation) + NewLine + NewLine + 'Application' + NewLine + Space + ActivePath +
      NewLine + NewLine + 'Company data to keep' + NewLine + Space + DataLocation + NewLine + NewLine +
      'A verified encrypted backup will be saved in Backups\maintenance. No database migrations will run.' + NewLine + NewLine;
    if Operation = 'uninstall' then
      Result := Result + 'Only the application, previous installer version and its own shortcuts will be removed. Use Reconnect to use the retained data again.'
    else if Operation = 'reconnect' then
      Result := Result + 'Setup will verify the retained data and restore the application and shortcuts. Use your existing account to sign in.' + NewLine + InfoTasks
    else Result := Result + 'After setup, open the portal to resume service.' + NewLine + InfoTasks;
    Exit;
  end;
  if Importing then Result := 'Import a separate copy from' + NewLine + Space + SourceFolder + NewLine +
    'The original stays in place. Mail and startup will remain paused.' + NewLine + NewLine
  else Result := 'New installation' + NewLine;
  Result := Result + 'Application' + NewLine + Space + InstallLocation('') + NewLine + NewLine +
    'Private data and encrypted backups' + NewLine + Space + DataLocation + NewLine + NewLine +
    'Portal address' + NewLine + Space + 'http://127.0.0.1:' + IntToStr(WebPort) + '/' + NewLine +
    Space + 'This computer only' + NewLine + NewLine + InfoTasks;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var P, PsArgs: String;
    Code: Integer;
    Free, Total: Int64;
begin
  Result := Existing;
  if Result <> '' then Exit;
  if Importing and not ValidSource then begin Result := 'Select a supported native application folder.'; Exit; end;
  if (ExpandConstant('{param:DIR|}') <> '') or
     (CompareText(RemoveBackslashUnlessRoot(ExpandConstant('{app}')), InstallLocation('')) <> 0) then begin
    Result := 'The installation location cannot be overridden.'; Exit;
  end;
  if not Maintenance and (WebPort = 0) then begin Result := 'Invalid web port.'; Exit; end;
  if not GetSpaceOnDisk64(ExtractFileDrive(InstallLocation('')) + '\',Free,Total) or (Free < 1073741824) then begin
    Result := 'Setup needs at least 1 GB of free disk space.'; Exit;
  end;
  if Maintenance then Exit;
  P := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  PsArgs := '-NoProfile -NonInteractive -Command "try { ' +
    'if (([Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {exit 20}; ';
  if not Trial and Fresh then
    PsArgs := PsArgs +
      '$d=[Environment]::GetFolderPath(''DesktopDirectory''); $m=[Environment]::GetFolderPath(''Programs''); ' +
      'if (!$d -or !$m) {exit 14}; ' +
      'if ((Test-Path -LiteralPath ($d+''\Ticket Support System\.local'')) -or (Test-Path -LiteralPath ($d+''\Ticket Support System\.portable''))) {exit 15}; ';
  PsArgs := PsArgs + '$s=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, ' +
    IntToStr(WebPort) + '); $s.Server.ExclusiveAddressUse=$true; $s.Start(); $s.Stop(); exit 0 } catch { exit 1 }"';
  if not ExecAsOriginalUser(P,PsArgs,'',SW_HIDE,ewWaitUntilTerminated,Code) then
    Result := 'Windows could not start the setup checks.'
  else case Code of
    0: Result := '';
    14: Result := 'Windows shortcut folders are unavailable.';
    15: Result := 'An existing installation or shortcut was detected. No files have been replaced.';
    20: Result := 'Start Setup normally from your Windows account and allow the Windows approval prompt. Do not use Run as administrator.';
  else
    Result := 'The web port is unavailable. Go back and choose a different port.';
  end;
  if Result = '' then begin
    if not FileExists(ExpandConstant('{tmp}\maintenance_links.ps1')) then
      ExtractTemporaryFile('maintenance_links.ps1');
    PsArgs := '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' +
      ExpandConstant('{tmp}\maintenance_links.ps1') + '" -Action install -InstallRoot "' + ActivePath + '"';
    if WizardIsTaskSelected('desktop') then PsArgs := PsArgs + ' -Desktop';
    if Fresh and WizardIsTaskSelected('startup') then PsArgs := PsArgs + ' -Startup';
    if Trial then PsArgs := PsArgs + ' -Trial';
    if not ExecAsOriginalUser(P,PsArgs,'',SW_HIDE,ewWaitUntilTerminated,Code) then
      Result := 'Windows could not check the shortcut locations.'
    else if Code = 15 then
      Result := 'A requested shortcut already exists. Keep the existing shortcut and deselect that option, or move the shortcut before retrying.'
    else if Code <> 0 then
      Result := 'A shortcut folder is unavailable. Check permissions before trying again.';
  end;
  if Result <> '' then Log(Result);
end;

procedure InstallData;
var Args, Problem, Msg, Marker: String;
    ExitCode: Integer;
begin
  Failed := True;
  WizardForm.StatusLabel.Caption := 'Creating the database and verifying encrypted backups. This can take several minutes.';
  Args := '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' +
          ExpandConstant('{app}\Launchers\configure.ps1') + '" -Port ' + IntToStr(WebPort);
  if Importing then begin
    WizardForm.StatusLabel.Caption := 'Verifying the offline copy, encrypted backup and restored records. This can take several minutes.';
    Args := Args + ' -SourceRoot "' + SourceFolder + '"';
  end;
  if WizardIsTaskSelected('desktop') then Args := Args + ' -Desktop';
  if Fresh and WizardIsTaskSelected('startup') then Args := Args + ' -Startup';
  if Trial then Args := Args + ' -Trial';
  if not ExecAsOriginalUser(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
       Args,ExpandConstant('{app}'),SW_HIDE,ewWaitUntilTerminated,ExitCode) then
    ExitCode := 22;
  if ExitCode <> 0 then begin
    case ExitCode of
      12: Msg := 'A data folder already exists. Setup will not replace it.';
      14: Msg := 'A Windows shortcut folder is unavailable.';
      15: Msg := 'A shortcut with the same name already exists. It was not replaced.';
      16: Msg := 'The web port became unavailable.';
      18: Msg := 'The private folder permissions could not be verified.';
      20: Msg := 'Please start Setup normally from the Windows account that will run this portal.';
      19: Msg := 'Verification failed. Ensure the source is stopped and uses a supported native database, configuration and recovery keys. See setup.log in the private TSS-New folder under ProgramData.';
    else
      Msg := 'Windows could not complete initial configuration. Check folder permissions and prerequisites.';
    end;
    Log('Configuration failed with exit code ' + IntToStr(ExitCode));
    { This folder was absent before setup. Keep failed files separate so a corrected installation can retry. }
    if Absent(DataLocation) and Absent(ExpandConstant('{app}\Application\.local\state-dir.txt')) and
       (CompareText(ExpandConstant('{app}'), InstallLocation('')) = 0) and
       ((GetAttrs(InstallLocation('')) and $400) = 0) and
       (Lowercase(GetSHA256OfFile(ExpandConstant('{app}\Manifest.json'))) = '{#ApprovedManifest}') then begin
      Problem := InstallLocation('') + ' - Incomplete ' + GetDateTimeString('yyyymmdd-hhnnss', '-', '-');
      if Absent(Problem) and RenameFile(InstallLocation(''), Problem) then
        Log('Unconfigured application set aside for a safe retry.');
    end;
    if WizardSilent then Exit;
    SuppressibleMsgBox(Msg + #13#10 + 'No existing installation was replaced. The original remains available.', mbError, MB_OK, IDOK);
    Abort;
  end;
  Marker := ExpandConstant('{app}\Application\.local\state-dir.txt');
  if (not Absent(Marker)) or (not ForceDirectories(ExtractFileDir(Marker))) or
    (not SaveStringToFile(Marker,Utf8Encode(DataLocation),False)) then
    RaiseException('Setup could not link the application to the new data folder. Existing data has been preserved.');
  Completed := True;
  Failed := False;
  if Importing then Log('Native import verified. Original preserved. Mail paused.')
  else Log('Fresh portal installation verified.');
end;

#include "maintenance.iss"
procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and Maintenance then begin
    if Failed then begin
      WizardForm.FinishedHeadingLabel.Caption := 'Maintenance stopped';
      WizardForm.FinishedLabel.Caption := 'Company data has been preserved. Review the error before continuing.';
      Exit;
    end;
    if Operation = 'uninstall' then begin
      WizardForm.FinishedHeadingLabel.Caption := 'Application removed';
      WizardForm.FinishedLabel.Caption := 'The portal and its shortcuts were removed. Your database, attachments, configuration, encrypted backups and recovery keys remain in ' + DataLocation + '. Run Setup and choose Reconnect to use them again.';
    end else begin
      WizardForm.FinishedHeadingLabel.Caption := 'Maintenance complete';
      WizardForm.FinishedLabel.Caption := 'The application is ready. Sign in with your existing account. The verified backup is in ' + DataLocation + '\Backups\maintenance.';
    end;
    if SavedFiles then WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10 + 'Changed files were kept in a Saved folder beside the application.';
  end else if (CurPageID = wpFinished) and Failed then begin
    WizardForm.FinishedHeadingLabel.Caption := 'Setup could not be completed';
    WizardForm.FinishedLabel.Caption := 'Check setup.log in the private TSS-New folder in ProgramData. Your original portal is unchanged.';
  end else if (CurPageID = wpFinished) and Importing and Completed then begin
    WizardForm.FinishedLabel.Caption := 'Sign in with your existing administrator account. Check your tickets, attachments and email settings before switching over.' + #13#10#13#10 +
      'Email and startup are paused. Keep the original stopped while using this copy. Verification results are in import-check.json in the new data folder.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    if Maintenance then Maintain else InstallData;
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  if Failed or not Completed then Result := 9 else Result := 0;
end;
