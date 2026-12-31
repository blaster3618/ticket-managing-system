[Setup]
AppId={{056A34B0-B9BE-481C-B40F-226B76ECF7A5}
AppName=Ticket Support System
AppVersion=1.0.0
AppVerName=Ticket Support System 1.0.0
VersionInfoVersion=1.0.0.0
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
OutputBaseFilename=TicketSupportSetup-1.0.0-x64
Compression=lzma2/fast
SolidCompression=yes
DiskSpanning=no
SetupLogging=no
ChangesEnvironment=no

[Messages]
WelcomeLabel1=Ticket Support System
WelcomeLabel2=Install a new portal, migrate an existing portal, or modify an installation.%n%nYou can stop the selected portal, its workers and PostgreSQL from Setup. Before making changes, Setup checks a private copy and verifies an encrypted backup.%n%nCompany data and recovery keys stay in place, including when you uninstall.
FinishedHeadingLabel=Your portal is ready
FinishedLabel=Open Ticket Support System to create your first administrator account. A private setup code will appear on this PC.%n%nKeep a separate secure copy of the backup key in the Recovery folder.

[Tasks]
Name: "desktop"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts"; Check: OfferDesktop

[Files]
Source: "..\work\payload\Launchers\maintenance_links.ps1"; Flags: dontcopy
Source: "..\work\payload\Launchers\boot-process.ps1"; Flags: dontcopy
Source: "..\work\payload\Launchers\basic-user.ps1"; Flags: dontcopy
Source: "stop-portal.ps1"; Flags: dontcopy
Source: "boot-task.ps1"; Flags: dontcopy
Source: "..\work\payload\Application\scripts\lan-addresses.ps1"; Flags: dontcopy
#include "..\work\files.iss"

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File ""{code:OpenLocation}\Launchers\open.ps1"""; WorkingDir: "{code:OpenLocation}"; Description: "Open Ticket Support System"; Flags: postinstall skipifsilent nowait runasoriginaluser runhidden; Check: ReadyToOpen

[Code]
#define RepairManifests "aaa57890f754f0ef1043e1061873fe67272ee82e1f898a3c5b779495ee520889|00a9197683634164e532179b947d343df03367adc9925ae2a109e28be4538588|ae415b8d6a81e82e5e9e0ad6bfcba25a00b6db53742f14f4580e0e079ac63686"
var
  ModePage, InstallPage, ModifyPage, TargetPage, StartupPage, AccessPage: TInputOptionWizardPage;
  AddressPage: TInputQueryWizardPage;
  PreferencesTarget: String;
  OriginalUserMode: Integer;
  SavedFiles: Boolean;
  SourcePage, DataPage: TInputDirWizardPage;
  StopButton: TNewButton;
  SelectedTarget, LockedData: String;
  PortPage: TInputQueryWizardPage;
  Completed: Boolean;
  Failed: Boolean;

function GetAttrs(Path: String): Cardinal;
  external 'GetFileAttributesW@kernel32.dll stdcall';

function DriveType(Root: String): Cardinal;
  external 'GetDriveTypeW@kernel32.dll stdcall';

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

function DirectUninstall: Boolean;
begin
  Result := Lowercase(ExpandConstant('{param:MAINTAIN|}')) = 'uninstall';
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
    2: case ModifyPage.SelectedValueIndex of
      1: Result := 'upgrade';
      2: Result := 'repair';
      3: Result := 'uninstall';
    else Result := 'modify';
    end;
  else
    if (InstallPage <> nil) and (InstallPage.SelectedValueIndex = 1) then Result := 'reconnect'
    else Result := 'new';
  end;
end;

function Maintenance: Boolean;
begin
  Result := (Operation = 'upgrade') or (Operation = 'repair') or (Operation = 'modify') or
     (Operation = 'uninstall') or (Operation = 'reconnect');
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
  Result := (Operation <> 'uninstall') and (Operation <> 'modify');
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

function PreferencesKey: String;
begin
  Result := 'Software\Ticket Support System\Maintenance\';
  if ImportedTarget then Result := Result + 'Imported' else Result := Result + 'Standard';
end;

function ConfigureAccess: Boolean;
begin
  Result := Fresh or (Operation = 'modify');
end;

function AddressText(Address: String): Boolean;
var I: Integer;
begin
  Result := False;
  if (Length(Address) < 7) or (Length(Address) > 15) then Exit;
  for I := 1 to Length(Address) do
    if Pos(Copy(Address,I,1),'0123456789.') = 0 then Exit;
  Result := True;
end;

function StoredPreferences(var Value: String): Boolean;
begin
  Result := RegQueryStringValue(HKLM64, PreferencesKey, 'Preferences', Value) and
    (Pos(Copy(Value,1,1),'012') <> 0) and (Copy(Value,2,1) = '|') and
    ((Length(Value) = 2) or AddressText(Copy(Value,3,Length(Value))));
end;

function ReadPreferences: String;
begin
  Result := '0|';
  if Trial then Exit;
  if not StoredPreferences(Result) then begin
    Result := '0|';
    if FileExists(ExpandConstant('{userstartup}\Start ') + ExtractFileName(ActivePath) + '.lnk') then Result := '1|';
  end;
end;

function LanAddress: String;
begin
  Result := '';
  if ConfigureAccess and (AccessPage.SelectedValueIndex = 1) then
    Result := Trim(AddressPage.Values[0]);
end;

function AccessSummary(NewLine: String): String;
begin
  Result := '';
  if not ConfigureAccess then Exit;
  Result := StartupPage.CheckListBox.Items[StartupPage.SelectedValueIndex] + NewLine +
    AccessPage.CheckListBox.Items[AccessPage.SelectedValueIndex];
  if LanAddress <> '' then Result := Result + ' (' + LanAddress + ')';
  Result := Result + NewLine + NewLine;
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

function DefaultDataLocation: String;
begin
  if Trial then Result := TrialRoot + '\ProgramData\Ticket Support System'
  else Result := ExpandConstant('{commonappdata}\Ticket Support System');
  if ImportedTarget then Result := Result + ' - Imported';
end;

function PlainDirectory(Path: String): Boolean;
begin
  Result := (GetAttrs(Path) and $410) = $10;
end;

function PlainFile(Path: String): Boolean;
begin
  Result := (GetAttrs(Path) and $410) = 0;
end;

function LinkedData(ApplicationPath: String): String;
var Marker: String;
    Bytes: AnsiString;
    Size: Int64;
begin
  Result := '';
  Marker := ApplicationPath + '\Application\.local\state-dir.txt';
  if PlainDirectory(ApplicationPath) and PlainDirectory(ApplicationPath + '\Application') and
     PlainDirectory(ExtractFileDir(Marker)) and PlainFile(Marker) and FileSize64(Marker,Size) and
     (Size < 4096) and LoadStringFromFile(Marker, Bytes) then begin
    Result := Trim(Utf8Decode(Bytes));
    if Copy(Result,1,1) = #$FEFF then Delete(Result,1,1);
  end;
end;

function DataLocation: String;
begin
  if LockedData <> '' then begin Result := LockedData; Exit; end;
  Result := DefaultDataLocation;
  if Maintenance then begin
    if Operation = 'reconnect' then begin
      if DataPage <> nil then Result := RemoveBackslashUnlessRoot(Trim(DataPage.Values[0]));
    end else Result := LinkedData(ActivePath);
  end;
end;

function ValidDataPath(Path: String): Boolean;
var Cursor, Parent, Other: String;
    I: Integer;
begin
  Result := False;
  if Trial and (CompareText(Path, DefaultDataLocation) <> 0) then Exit;
  if (Length(Path) < 4) or (Length(Path) > 4095) or (Copy(Path,2,2) <> ':\') or
      (Pos(UpperCase(Copy(Path,1,1)), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') = 0) then Exit;
  for I := 4 to Length(Path) do
    if (Ord(Path[I]) < 32) or (Pos(Copy(Path,I,1), ':"<>|?*/') > 0) then Exit;
  if (DriveType(Copy(Path,1,3)) <> 3) or (CompareText(ExpandFileName(Path),Path) <> 0) then Exit;
  if (Pos(UpperCase(AddBackslash(ExtractFileDir(ActivePath))),UpperCase(AddBackslash(Path))) = 1) or
     (Pos(UpperCase(AddBackslash(Path)),UpperCase(AddBackslash(ActivePath))) = 1) then Exit;
  Cursor := Path;
  while Length(Cursor) > 3 do begin
    if ((GetAttrs(Cursor) and $400) <> 0) or not DirExists(Cursor) then Exit;
    Parent := ExtractFileDir(Cursor);
    if Length(Parent) >= Length(Cursor) then Exit;
    Cursor := Parent;
  end;
  if ImportedTarget then Other := 'Ticket Support System'
  else Other := 'Ticket Support System - Imported';
  if CompareText(ExtractFileName(Path),Other) = 0 then Exit;
  if CompareText(LinkedData(ExtractFileDir(ActivePath) + '\' + Other),Path) = 0 then Exit;
  Result := True;
end;

function ReadyToOpen: Boolean;
begin
  Result := Completed and not Trial and (Operation <> 'uninstall');
end;

function RemovalArchive(Path, Name: String): Boolean;
var I: Integer;
    Stream: TFileStream;
    Header: AnsiString;
begin
  Result := False;
  if (Length(Name) <> 47) or (Copy(Name,1,10) <> 'uninstall-') or (Name[19] <> 'T') or
     (Copy(Name,26,2) <> 'Z-') or (Copy(Name,44,4) <> '.age') or not PlainFile(Path + Name) then Exit;
  for I := 11 to 25 do
    if (I <> 19) and (Pos(Copy(Name,I,1),'0123456789') = 0) then Exit;
  for I := 28 to 43 do
    if Pos(Copy(Name,I,1),'0123456789abcdef') = 0 then Exit;
  try
    Stream := TFileStream.Create(Path + Name, fmOpenRead or fmShareDenyNone);
    try
      SetLength(Header,22);
      Result := (Stream.Read(Header,22) = 22) and (Header = 'age-encryption.org/v1' + #10);
    finally
      Stream.Free;
    end;
  except
    Result := False;
  end;
end;

function Retained(Path: String): Boolean;
var Search: TFindRec;
    Version: AnsiString;
    Size: Int64;
    Folder: String;
begin
  Result := False;
  Folder := Path + '\Backups\maintenance\';
  if not (PlainDirectory(Path) and PlainDirectory(Path + '\Database') and
    PlainFile(Path + '\Database\PG_VERSION') and FileSize64(Path + '\Database\PG_VERSION',Size) and
    (Size <= 8) and LoadStringFromFile(Path + '\Database\PG_VERSION',Version) and (Trim(Version) = '17') and
    PlainDirectory(Path + '\Database\global') and PlainFile(Path + '\Database\global\pg_control') and
    PlainDirectory(Path + '\Attachments') and PlainDirectory(Path + '\Logs') and
    PlainDirectory(Path + '\Configuration') and PlainFile(Path + '\Configuration\dev-env.ps1') and
    PlainFile(Path + '\Configuration\web-port.txt') and PlainDirectory(Path + '\Recovery') and
    PlainFile(Path + '\Recovery\backup-identity.txt') and PlainFile(Path + '\Recovery\backup-recipient.txt') and
    PlainDirectory(Path + '\Backups') and PlainDirectory(Path + '\Backups\maintenance')) then Exit;
  if FindFirst(Folder + 'uninstall-*.age', Search) then try
    repeat
      Result := RemovalArchive(Folder, Search.Name);
    until Result or not FindNext(Search);
  finally
    FindClose(Search);
  end;
end;

function PreviousProblem: String;
var Previous, Manifest, Digest, Data: String;
begin
  Result := '';
  Previous := ActivePath + ' - Previous';
  if Absent(Previous) then Exit;
  Result := 'Setup cannot verify the previous application. Preserve this folder and its original data for recovery.' + #13#10 + Previous;
  Manifest := Previous + '\Manifest.json';
  Data := LinkedData(Previous);
  if (Data = '') or not PlainFile(Manifest) then Exit;
  try
    Digest := Lowercase(GetSHA256OfFile(Manifest));
  except
    Exit;
  end;
  if (Digest <> '{#ApprovedManifest}') and (Pos('|' + Digest + '|','|{#PreviousManifests}|') = 0) then Exit;
  if (CompareText(Data,DataLocation) <> 0) and
     ((CompareText(Data,DefaultDataLocation) <> 0) or not Absent(DefaultDataLocation)) then begin
    Result := 'The previous application points to another data folder. Verify the original data before proceeding.' + #13#10 + Data;
    Exit;
  end;
  Result := '';
end;

function CheckTarget: String;
begin
  Result := '';
  if Operation = 'reconnect' then begin
    if not Absent(ActivePath) then
      Result := 'An application is already present. Choose Repair or Upgrade instead.'
    else if not ValidDataPath(DataLocation) then
      Result := 'Choose the private data folder for this installation on a local drive. Linked folders and data used by another portal cannot be selected.'
    else if not Retained(DataLocation) then
      Result := 'No complete retained portal was found here. Select the folder with the PostgreSQL 17 database, attachments, logs, configuration, recovery keys and encrypted uninstall backup.'
    else if not Absent(DataLocation + '\Database\postmaster.pid') then
      Result := 'Stop PostgreSQL before reconnecting. Keep the PID file in place.';
  end
  else if Absent(ActivePath) and not Absent(ActivePath + ' - Previous') then
    Result := 'Only a previous application copy remains. Choose Install a portal to reinstall using retained data or start a new portal. Keep the previous copy for recovery.'
  else if not FileExists(ActivePath + '\Manifest.json') then
    Result := 'No supported installation was found at ' + ActivePath + '. For a manual installation, choose Migrate instead.'
  else if not ValidDataPath(DataLocation) or
          not DirExists(DataLocation + '\Database') then
    Result := 'The application and data folders could not be matched. Restore the missing marker or data before proceeding.'
  else if not Absent(DataLocation + '\Database\postmaster.pid') then
    Result := 'Use Stop portal and workers to stop this installation and PostgreSQL. Do not delete the PID file.';
end;

function ManualLocation: String;
begin
  Result := ExpandConstant('{userdesktop}\Ticket Support System');
  if FileExists(Result + '\.local\state-dir.txt') and FileExists(Result + '\manage.py') then Exit;
  Result := ExpandConstant('{commonpf64}\Ticket Support System');
  if not FileExists(Result + '\Manifest.json') and FileExists(Result + '\Application\.local\state-dir.txt') and
     FileExists(Result + '\Application\manage.py') then Exit;
  Result := '';
end;

function Existing: String;
begin
  Result := '';
  if not Absent(ActivePath + ' - Maintenance') or not Absent(ActivePath + ' - Replaced') then
    Result := 'A previous maintenance operation may be incomplete. Preserve the application and data folders for recovery.' + #13#10 + ActivePath
  else if Maintenance then Result := CheckTarget
  else if not Absent(ActivePath) then
    Result := 'An application folder already exists or cannot be inspected. Choose Modify installation for an installed portal or Migrate for a manual portal.' + #13#10 + ActivePath
  else if not Absent(DataLocation) then begin
    if Retained(DataLocation) then
      Result := 'Retained portal data found. Choose Install a portal, then Reinstall using existing data.'
    else
      Result := 'The data folder exists or cannot be inspected. Verify the database, configuration, recovery keys and uninstall backup before proceeding. Setup will not replace it.';
    Result := Result + #13#10 + DataLocation;
  end else if not Trial and Fresh and (ManualLocation <> '') then
    Result := 'A manual installation was detected. Choose Migrate to make a separate verified copy.';
  if (Result = '') and (not Maintenance or (Operation = 'reconnect')) then Result := PreviousProblem;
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
  if WizardSilent and (Operation = 'modify') and not Trial then Exit;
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

procedure StopPortal(Sender: TObject); forward;

procedure InitializeWizard;
var Initial, Standard, Digest: String;
begin
  Initial := Operation;
  Standard := ExpandConstant('{commonpf64}\Ticket Support System');
  if Trial then Standard := TrialRoot + '\Program Files\Ticket Support System';
  if DirectUninstall then begin
    WizardForm.WelcomeLabel1.Caption := 'Uninstall and keep all data';
    WizardForm.WelcomeLabel2.Caption := 'Select the portal to remove. Setup will verify an encrypted backup and keep your database, attachments, settings, backups and recovery keys.';
  end;
  ModePage := CreateInputOptionPage(wpWelcome, 'Set up Ticket Support System', 'Choose what you want to do',
    'Setup selects a recommended action based on the portals it finds on this PC.', True, False);
  ModePage.Add('Install a portal - start fresh or reuse retained data');
  ModePage.Add('Migrate an existing portal (PostgreSQL 17)');
  ModePage.Add('Modify installation - startup, LAN, upgrade, repair or uninstall');
  InstallPage := CreateInputOptionPage(ModePage.ID, 'Install a portal', 'Choose where to start',
    'Use existing data if you previously uninstalled the software and kept the data folder.', True, False);
  InstallPage.Add('Install a new portal');
  InstallPage.Add('Reinstall using existing data');
  InstallPage.SelectedValueIndex := 0;
  ModifyPage := CreateInputOptionPage(InstallPage.ID, 'Modify installation', 'Choose a change',
    'Choose Upgrade for an older version. Change settings or repair with the installer for your current version. Uninstall keeps company data and recovery keys.', True, False);
  ModifyPage.Add('Change startup and network access');
  ModifyPage.Add('Upgrade an existing installation');
  ModifyPage.Add('Repair the current installation');
  ModifyPage.Add('Uninstall and keep all data');
  ModifyPage.SelectedValueIndex := 0;
  TargetPage := CreateInputOptionPage(ModifyPage.ID, 'Portal location', 'Select the original installation type',
    'Choose the portal to maintain. The stop button closes its web server, email workers and PostgreSQL. Other installations keep running.', True, False);
  TargetPage.Add('Standard installation');
  TargetPage.Add('Imported installation');
  TargetPage.SelectedValueIndex := 0;
  if (LowerCase(ExpandConstant('{param:PORTAL|standard}')) = 'imported') or
     (not WizardSilent and (ExpandConstant('{param:PORTAL|}') = '') and
      not FileExists(Standard + '\Manifest.json') and FileExists(Standard + ' - Imported\Manifest.json')) then
    TargetPage.SelectedValueIndex := 1;
  StopButton := TNewButton.Create(WizardForm);
  StopButton.Parent := TargetPage.Surface;
  StopButton.Caption := 'Stop portal and workers';
  StopButton.Width := ScaleX(185);
  StopButton.Height := ScaleY(28);
  StopButton.Top := TargetPage.SurfaceHeight - StopButton.Height - ScaleY(8);
  TargetPage.CheckListBox.Height := StopButton.Top - TargetPage.CheckListBox.Top - ScaleY(8);
  StopButton.OnClick := @StopPortal;
  ModePage.SelectedValueIndex := 0;
  if Initial = 'import' then ModePage.SelectedValueIndex := 1
  else if Initial = 'reconnect' then InstallPage.SelectedValueIndex := 1
  else if Initial <> 'new' then begin
    ModePage.SelectedValueIndex := 2;
    if Initial = 'upgrade' then ModifyPage.SelectedValueIndex := 1
    else if Initial = 'repair' then ModifyPage.SelectedValueIndex := 2
    else if Initial = 'uninstall' then ModifyPage.SelectedValueIndex := 3;
  end else if not WizardSilent then begin
    if FileExists(Standard + '\Manifest.json') or FileExists(Standard + ' - Imported\Manifest.json') then begin
      ModePage.SelectedValueIndex := 2;
      ModifyPage.SelectedValueIndex := 1;
      Digest := LowerCase(GetSHA256OfFile(ActivePath + '\Manifest.json'));
      if (Digest = '{#ApprovedManifest}') or (Pos('|' + Digest + '|','|{#RepairManifests}|') > 0) then
        ModifyPage.SelectedValueIndex := 2;
    end else if Retained(DefaultDataLocation) then InstallPage.SelectedValueIndex := 1
    else if Retained(DefaultDataLocation + ' - Imported') then begin
      TargetPage.SelectedValueIndex := 1;
      InstallPage.SelectedValueIndex := 1;
    end else if ManualLocation <> '' then ModePage.SelectedValueIndex := 1;
  end;
  DataPage := CreateInputDirPage(TargetPage.ID, 'Browse for existing data', 'Select the retained data folder',
    'Choose the original folder or its new location on a local drive. It must contain the stopped database, configuration, recovery keys and uninstall backup. Setup will verify a private copy and show the company and ticket counts before reconnecting.',
    False, '');
  DataPage.Add('Existing data folder');
  DataPage.Values[0] := DefaultDataLocation;
  SelectedTarget := ActivePath;
  SourcePage := CreateInputDirPage(DataPage.ID, 'Migrate an existing portal', 'Select the original application folder',
    'Choose a trusted portal folder containing manage.py and .local\state-dir.txt, or its installed parent folder. Stop the portal, its workers and PostgreSQL before continuing. The original will stay in place.',
    False, '');
  SourcePage.Add('Existing application folder');
  SourcePage.Values[0] := ExpandConstant('{param:IMPORT|}');
  if (not WizardSilent) and (SourcePage.Values[0] = '') then SourcePage.Values[0] := ManualLocation;
  PortPage := CreateInputQueryPage(SourcePage.ID, 'Portal address', 'Choose a port on this computer',
    'Keep 8080 unless another program uses it. PostgreSQL always stays on this PC.');
  PortPage.Add('Web port (1024 to 65535)', False);
  PortPage.Values[0] := ExpandConstant('{param:PORT|8080}');
  PortPage.Edits[0].MaxLength := 5;
  StartupPage := CreateInputOptionPage(PortPage.ID, 'Startup', 'When should the portal start?',
    'Before sign-in uses a restricted Windows task under your account. Use local storage and approve Setup with this same account. Automatic startup is optional.', True, False);
  StartupPage.Add('Start manually');
  StartupPage.Add('Start automatically after Windows sign-in');
  StartupPage.Add('Start automatically when Windows boots, before sign-in');
  StartupPage.SelectedValueIndex := 0;
  AccessPage := CreateInputOptionPage(StartupPage.ID, 'Network access', 'Who can reach the portal?',
    'LAN uses unencrypted HTTP for trusted test networks. Setup never changes your IP address, firewall or router. Public access requires a separate HTTPS deployment.', True, False);
  AccessPage.Add('This computer only');
  AccessPage.Add('This computer and a trusted local network (LAN)');
  AccessPage.SelectedValueIndex := 0;
  AddressPage := CreateInputQueryPage(AccessPage.ID, 'Trusted LAN address', 'Choose the address on this PC',
    'Enter the private IPv4 address shown by ipconfig on your Private or Domain network. Reserve it on your router first. Allow the web port only from your trusted subnet in Windows Firewall.');
  AddressPage.Add('Fixed or reserved IPv4 address', False);
  AddressPage.Edits[0].MaxLength := 15;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := ((PageID = ModePage.ID) and DirectUninstall) or
    ((PageID = InstallPage.ID) and (ModePage.SelectedValueIndex <> 0)) or
    ((PageID = ModifyPage.ID) and (DirectUninstall or (ModePage.SelectedValueIndex <> 2))) or
    (((PageID = StartupPage.ID) or (PageID = AccessPage.ID)) and not ConfigureAccess) or
    ((PageID = AddressPage.ID) and (not ConfigureAccess or (AccessPage.SelectedValueIndex <> 1))) or
    ((PageID = DataPage.ID) and (Operation <> 'reconnect')) or ((PageID = SourcePage.ID) and not Importing) or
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
var Problem, Digest: String;
begin
  Result := True;
  if (CurPageID = TargetPage.ID) and (Operation = 'reconnect') and (SelectedTarget <> ActivePath) then begin
    SelectedTarget := ActivePath;
    DataPage.Values[0] := DefaultDataLocation;
  end;
  if ((CurPageID = ModePage.ID) and Importing) or ((CurPageID = InstallPage.ID) and Fresh) or
     ((CurPageID = TargetPage.ID) and Maintenance and (Operation <> 'reconnect')) or
     ((CurPageID = DataPage.ID) and (Operation = 'reconnect')) then begin
    WizardForm.DirEdit.Text := InstallLocation('');
    Problem := Existing;
    if (Problem = '') and ((Operation = 'modify') or (Operation = 'upgrade')) then begin
      Digest := Lowercase(GetSHA256OfFile(ActivePath + '\Manifest.json'));
      if Pos('|' + Digest + '|','|{#RepairManifests}|') > 0 then
        Problem := 'Choose Repair the current installation to apply the corrected 1.0.0 files before changing startup or network access.'
      else if (Operation = 'modify') and (Digest <> '{#ApprovedManifest}') then
        Problem := 'Use Upgrade for an older portal before changing startup or network access. Otherwise run Setup for the installed version.';
    end;
    if Problem <> '' then begin
      SuppressibleMsgBox(Problem, mbError, MB_OK, IDOK);
      Result := False; Exit;
    end;
  end;
  if (CurPageID = SourcePage.ID) and Importing and not ValidSource then begin
    SuppressibleMsgBox('Select the original portal folder with its state-dir.txt marker. Docker and external databases cannot be migrated.', mbError, MB_OK, IDOK);
    Result := False; Exit;
  end;
  if (CurPageID = PortPage.ID) and (WebPort = 0) then begin
    SuppressibleMsgBox('Enter a port number from 1024 to 65535.', mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

function PreservationNotice(NewLine: String): String;
begin
  Result := '';
  if (not Maintenance or (Operation = 'reconnect')) and not Absent(ActivePath + ' - Previous') then
    Result := NewLine + NewLine + 'Setup will preserve this earlier application in a folder named ' + ActivePath + ' - Previous - Preserved followed by the date and time. Setup will not import data from this copy.';
end;

function UpdateReadyMemo(Space, NewLine, InfoUser, InfoDir, InfoType, InfoComponents, InfoGroup, InfoTasks: String): String;
begin
  if Maintenance then begin
    if Operation = 'reconnect' then Result := InstallPage.CheckListBox.Items[1]
    else Result := ModifyPage.CheckListBox.Items[ModifyPage.SelectedValueIndex];
    Result := Result + NewLine + AccessSummary(NewLine) + NewLine + 'Application' + NewLine + Space + ActivePath +
      NewLine + NewLine + 'Company data to keep' + NewLine + Space + DataLocation + NewLine + NewLine +
      'A verified encrypted backup will be saved in Backups\maintenance. No database migrations will run.' + NewLine + NewLine;
    if Operation = 'uninstall' then
      Result := Result + 'Only the application, previous installer version and its own shortcuts will be removed. Choose Reinstall using existing data to use the retained data again.'
    else if Operation = 'reconnect' then
      Result := Result + 'Setup will verify the retained data and ask you to confirm the database location, counts and backup date before reconnecting. Sign in with your existing account.' + NewLine + InfoTasks + PreservationNotice(NewLine)
    else Result := Result + 'After setup, open the portal to resume service.' + NewLine + InfoTasks;
    Exit;
  end;
  if Importing then Result := 'Migrate a separate copy from' + NewLine + Space + SourceFolder + NewLine +
    'The original stays in place. Mail and startup will remain paused.' + NewLine + NewLine
  else Result := 'Install a new portal' + NewLine;
  Result := Result + 'Application' + NewLine + Space + InstallLocation('') + NewLine + NewLine +
    'Private data and encrypted backups' + NewLine + Space + DataLocation + NewLine + NewLine +
    'Portal address' + NewLine + Space + 'http://127.0.0.1:' + IntToStr(WebPort) + '/' + NewLine +
    NewLine + AccessSummary(NewLine) + InfoTasks + PreservationNotice(NewLine);
end;


function BootArguments(Action: String): String;
begin
  if not FileExists(ExpandConstant('{tmp}\boot-task.ps1')) then ExtractTemporaryFile('boot-task.ps1');
  Result := '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' +
    ExpandConstant('{tmp}\boot-task.ps1') + '" -Action ' + Action + ' -Portal ';
  if ImportedTarget then Result := Result + 'Imported' else Result := Result + 'Standard';
end;

function ExecPortalUser(Image, Args, WorkDir: String; var Code: Integer): Boolean;
var Shell, Probe, Helper: String;
    Status: Integer;
begin
  { Probe once before any side effects. Never retry a failed operation with more rights. }
  Result := False;
  Code := 25;
  Shell := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if OriginalUserMode = 0 then begin
    Probe := '-NoProfile -NonInteractive -Command "$ErrorActionPreference=''Stop''; ' +
      '$id=[Security.Principal.WindowsIdentity]::GetCurrent(); ' +
      'if (!([Security.Principal.WindowsPrincipal]::new($id)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {exit 10}; ' +
      'if ($id.User.Value -match ''^S-1-5-21-(?:\d+-){3}500\z'') {exit 11}; exit 20"';
    if not ExecAsOriginalUser(Shell,Probe,ExpandConstant('{sys}'),SW_HIDE,ewWaitUntilTerminated,Status) then Exit;
    if (Status <> 10) and (Status <> 11) and (Status <> 20) then Exit;
    OriginalUserMode := Status;
  end;
  if OriginalUserMode = 20 then begin
    Code := 20;
    Result := True;
    Exit;
  end;
  if OriginalUserMode = 11 then begin
    if Trial then Exit;
    Helper := ExpandConstant('{tmp}\basic-user.ps1');
    if not FileExists(Helper) then ExtractTemporaryFile('basic-user.ps1');
    { Keep the inner command line opaque to PowerShell -File. Quoted paths here
      are files or directories without trailing backslashes. No shell evaluation. }
    StringChangeEx(Args, '"', '\"', True);
    Args := '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' + Helper +
      '" -Image "' + Image + '" -Parameters " ' + Args + '"';
    Image := Shell;
    if WorkDir = '' then WorkDir := ExpandConstant('{sys}');
  end;
  Result := ExecAsOriginalUser(Image,Args,WorkDir,SW_HIDE,ewWaitUntilTerminated,Code);
end;

function BasicUserError: String;
begin
  Result := 'Windows could not start a limited process for this account. Use a regular Windows session and approve Setup. Keep Windows security settings enabled.';
end;

function CheckPreferences: String;
var P, Args, Sid, Address: String;
    Code, I: Integer;
    Output: TExecOutput;
begin
  Result := '';
  if Trial or not (ConfigureAccess or (Operation = 'uninstall')) then Exit;
  P := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if ConfigureAccess and (AccessPage.SelectedValueIndex = 1) then begin
    Result := 'Enter a private IPv4 address assigned to this PC on a Private or Domain network. Check ipconfig or select This computer only.';
    Address := LanAddress;
    if not AddressText(Address) then Exit;
    if not FileExists(ExpandConstant('{tmp}\lan-addresses.ps1')) then ExtractTemporaryFile('lan-addresses.ps1');
    Args := '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' +
      ExpandConstant('{tmp}\lan-addresses.ps1') + '" -CheckAddress ' + Address;
    if not ExecPortalUser(P,Args,'',Code) then begin Result := BasicUserError; Exit; end;
    if (Code = 20) or (Code = 25) then Result := BasicUserError;
    if Code <> 0 then Exit;
    Result := '';
  end;
  if not ((ConfigureAccess and (StartupPage.SelectedValueIndex = 2)) or
      (Copy(ReadPreferences,1,2) = '2|')) then Exit;
  Result := 'Cannot verify the Windows boot task. Use the same account to start and approve Setup. Check Task Scheduler or choose manual startup.';
  if not ExecAndCaptureOutput(P,BootArguments('Check'),ExpandConstant('{sys}'),SW_HIDE,ewWaitUntilTerminated,Code,Output)
    or (Code <> 0) or Output.Error or (GetArrayLength(Output.StdOut) <> 1) then Exit;
  Sid := Trim(Output.StdOut[0]);
  if Copy(Sid,1,4) <> 'S-1-' then Exit;
  for I := 5 to Length(Sid) do
    if Pos(Copy(Sid,I,1),'0123456789-') = 0 then Exit;
  Args := '-NoProfile -NonInteractive -Command "if ([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -ne ''' + Sid + ''') {exit 1}"';
  if not ExecPortalUser(P,Args,'',Code) or (Code = 20) or (Code = 25) then Result := BasicUserError
  else if Code = 0 then Result := '';
end;

function SetBootTask(Enable: Boolean): Boolean;
var Code: Integer;
    Action: String;
begin
  if Enable then Action := 'Enable' else Action := 'Disable';
  Result := Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),BootArguments(Action),
    ExpandConstant('{sys}'),SW_HIDE,ewWaitUntilTerminated,Code) and (Code = 0);
end;

function SavePreferences(Value: String): Boolean;
var Old: String;
begin
  Result := True;
  if Trial then Exit;
  Old := ReadPreferences;
  if Value = '' then begin
    if RegValueExists(HKLM64,PreferencesKey,'Preferences') then
      Result := RegDeleteValue(HKLM64,PreferencesKey,'Preferences');
  end else Result := RegWriteStringValue(HKLM64,PreferencesKey,'Preferences',Value);
  if not Result then Exit;
  if (Copy(Value,1,2) = '2|') or (Copy(Old,1,2) = '2|') then begin
    Result := SetBootTask(Copy(Value,1,2) = '2|');
    if not Result then
      if not RegWriteStringValue(HKLM64,PreferencesKey,'Preferences',Old) then
        Log('Failed to restore startup settings. Check the Windows boot task and LAN settings.');
  end;
end;

function RequestedPreferences: String;
begin
  if Operation = 'uninstall' then Result := ''
  else if ConfigureAccess then Result := IntToStr(StartupPage.SelectedValueIndex) + '|' + LanAddress
  else Result := '0|';  { Migration and reinstall start manually on this PC. }
end;

function MoveSlot(Source, Dest: String): Boolean; forward;

function PreservePrevious: String;
var Previous, Saved: String;
begin
  Result := Existing;
  Previous := ActivePath + ' - Previous';
  if (Result <> '') or Absent(Previous) then Exit;
  Saved := Previous + ' - Preserved ' + GetDateTimeString('yyyymmdd-hhnnss','-','-');
  if MoveSlot(Previous,Saved) then Log('Previous application preserved in ' + Saved)
  else Result := 'Could not preserve the previous application. Close any programs using this folder and try again.' + #13#10 + Previous;
end;

function ConflictMessage(Code: Integer): String;
begin
  case Code of
    12: Result := 'The data location is already in use. Check for a retained installation before retrying.' + #13#10 + DataLocation;
    23: Result := 'Native portal files were found in Ticket Support System on your desktop. Verify the original data and choose Migrate for a supported PostgreSQL 17 portal.';
    24: Result := 'A portable installation was detected in Ticket Support System on your desktop. Keep its data separate. Docker migration is unsupported.';
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var P, PsArgs: String;
    Code: Integer;
    Free, Total: Int64;
begin
  LockedData := '';
  Result := Existing;
  if Result <> '' then Exit;
  if Importing and not ValidSource then begin Result := 'Select a supported native application folder.'; Exit; end;
  if (ExpandConstant('{param:DIR|}') <> '') or
     (CompareText(RemoveBackslashUnlessRoot(ExpandConstant('{app}')), InstallLocation('')) <> 0) then begin
    Result := 'The installation location cannot be overridden.'; Exit;
  end;
  if not Maintenance and (WebPort = 0) then begin Result := 'Invalid web port.'; Exit; end;
  Result := CheckPreferences;
  if Result <> '' then Exit;
  if not GetSpaceOnDisk64(ExtractFileDrive(InstallLocation('')) + '\',Free,Total) or (Free < 1073741824) then begin
    Result := 'Setup needs at least 1 GB of free disk space.'; Exit;
  end;
  if Maintenance then begin
    { Retain the exact reviewed path even while the original application is moved aside. }
    LockedData := DataLocation;
    if Operation = 'reconnect' then Result := PreservePrevious;
    Exit;
  end;
  P := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  PsArgs := '-NoProfile -NonInteractive -Command "try { ' +
    'if (([Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {exit 20}; ';
  PsArgs := PsArgs + '$s=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, ' +
    IntToStr(WebPort) + '); $s.Server.ExclusiveAddressUse=$true; $s.Start(); $s.Stop(); exit 0 } catch { exit 1 }"';
  if not ExecPortalUser(P,PsArgs,'',Code) then
    Result := 'Windows could not start the setup checks.'
  else case Code of
    0: Result := '';
    25: Result := BasicUserError;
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
    if Fresh and (StartupPage.SelectedValueIndex = 1) then PsArgs := PsArgs + ' -Startup';
    if Trial then PsArgs := PsArgs + ' -Trial';
    if not ExecPortalUser(P,PsArgs,'',Code) then
      Result := 'Windows could not check the shortcut locations.'
    else if Code = 25 then Result := BasicUserError
    else if (Code = 12) or (Code = 23) or (Code = 24) then Result := ConflictMessage(Code)
    else if Code = 15 then
      Result := 'A requested shortcut already exists. Keep the existing shortcut and deselect that option, or move the shortcut before retrying.'
    else if Code <> 0 then
      Result := 'A shortcut folder is unavailable. Check permissions before trying again.';
  end;
  if Result = '' then Result := PreservePrevious;
  if Result <> '' then Log(Result);
end;

procedure StopPortal(Sender: TObject);
var Code: Integer;
    Args, Problem: String;
begin
  if Trial or WizardSilent or not Maintenance or (Operation = 'reconnect') then Exit;
  if not FileExists(ActivePath + '\Manifest.json') or not ValidDataPath(DataLocation) then begin
    MsgBox('Select an installed portal with a valid data folder.', mbError, MB_OK);
    Exit;
  end;
  StopButton.Enabled := False;
  StopButton.Caption := 'Stopping portal...';
  try
    if not FileExists(ExpandConstant('{tmp}\boot-process.ps1')) then ExtractTemporaryFile('boot-process.ps1');
    if not FileExists(ExpandConstant('{tmp}\stop-portal.ps1')) then ExtractTemporaryFile('stop-portal.ps1');
    Args := '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' +
            ExpandConstant('{tmp}\stop-portal.ps1') + '" -InstallRoot "' + ActivePath + '"';
    if not ExecPortalUser(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
            Args, ActivePath, Code) then Code := 60;
    case Code of
      0: Problem := '';
      25: Problem := BasicUserError;
      20: Problem := 'Start Setup normally from the account that runs this portal.';
      61: Problem := 'A backup or restore is in progress. Wait for it to finish before stopping the portal.';
      62: Problem := 'The portal workers are still closing. Wait a moment and try again.';
      63: Problem := 'PostgreSQL did not stop. Check the database log. Do not remove the PID file.';
    else
      Problem := 'Unable to verify the selected portal or its processes. Close it from the Windows account that started it before continuing.';
    end;
    if Problem = '' then MsgBox('The selected portal and database are stopped. Choose Next to continue.', mbInformation, MB_OK)
    else MsgBox(Problem, mbError, MB_OK);
  finally
    StopButton.Caption := 'Stop portal and workers';
    StopButton.Enabled := True;
  end;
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
  if Fresh and (StartupPage.SelectedValueIndex = 1) then Args := Args + ' -Startup';
  if Trial then Args := Args + ' -Trial';
  if not ExecPortalUser(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
       Args,ExpandConstant('{app}'),ExitCode) then
    ExitCode := 22;
  if ExitCode <> 0 then begin
    case ExitCode of
      12,23,24: Msg := ConflictMessage(ExitCode);
      14: Msg := 'A Windows shortcut folder is unavailable.';
      15: Msg := 'A shortcut with the same name already exists. It was not replaced.';
      16: Msg := 'The web port became unavailable.';
      18: Msg := 'The private folder permissions could not be verified.';
      25: Msg := BasicUserError;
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
    SuppressibleMsgBox(Msg + #13#10 + 'Setup stopped without replacing any existing installation.', mbError, MB_OK, IDOK);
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
var Saved: String;
begin
  if (CurPageID = StartupPage.ID) and (PreferencesTarget <> Operation + ActivePath) then begin
    PreferencesTarget := Operation + ActivePath;
    Saved := '0|';
    if Operation = 'modify' then Saved := ReadPreferences;
    StartupPage.SelectedValueIndex := 0;
    if Copy(Saved,1,2) = '1|' then StartupPage.SelectedValueIndex := 1
    else if Copy(Saved,1,2) = '2|' then StartupPage.SelectedValueIndex := 2;
    AddressPage.Values[0] := Copy(Saved,3,Length(Saved));
    AccessPage.SelectedValueIndex := 0;
    if AddressPage.Values[0] <> '' then AccessPage.SelectedValueIndex := 1;
  end;
  if CurPageID = TargetPage.ID then begin
    StopButton.Visible := Operation <> 'reconnect';
    if Operation = 'reconnect' then
      TargetPage.SubCaptionLabel.Caption := 'Choose the original installation type. You can browse for its retained data folder on the next page.'
    else
      TargetPage.SubCaptionLabel.Caption := 'Choose the portal to maintain. The stop button closes its web server, email workers and PostgreSQL. Other installations keep running.';
  end;
  if (CurPageID = wpFinished) and Maintenance then begin
    if Failed then begin
      WizardForm.FinishedHeadingLabel.Caption := 'Maintenance stopped';
      WizardForm.FinishedLabel.Caption := 'Company data has been preserved. Review the error before continuing.';
      Exit;
    end;
    if Operation = 'uninstall' then begin
      WizardForm.FinishedHeadingLabel.Caption := 'Application removed';
      WizardForm.FinishedLabel.Caption := 'The portal and its shortcuts were removed. Your database, attachments, configuration, encrypted backups and recovery keys remain in ' + DataLocation + '. Run Setup and choose Install a portal, then Reinstall using existing data to use them again.';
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
var Saved: Boolean;
    Current: String;
begin
  if CurStep = ssPostInstall then begin
    if Maintenance then Maintain else InstallData;
    if Completed and not Trial then begin
      UpdateUninstallSource;
      Saved := True;
      if Fresh or Importing then Saved := SavePreferences(RequestedPreferences)
      else if (Operation = 'upgrade') or (Operation = 'repair') then begin
        { Backfill older installations without reconfiguring a working boot task or LAN. }
        if not StoredPreferences(Current) then Saved := SavePreferences(ReadPreferences);
      end;
      if not Saved then begin
        Failed := True;
        Completed := False;
        RaiseException('The portal was installed. Startup or LAN settings could not be saved. Run Setup again and choose Modify installation to retry.');
      end;
    end;
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  if Failed or not Completed then Result := 9 else Result := 0;
end;
