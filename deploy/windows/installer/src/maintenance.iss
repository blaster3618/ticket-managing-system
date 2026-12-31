procedure UpdateUninstallSource;
var Key, SetupFile, Reference: String;
begin
  { Keep the verified source outside the immutable application and company data.
    A missing download never requires us to trust an arbitrary replacement. }
  Key := PreferencesKey;
  if Operation = 'uninstall' then begin
    if RegValueExists(HKLM64, Key, 'SetupSource') then
      if not RegDeleteValue(HKLM64, Key, 'SetupSource') then Log('Could not clear the saved Setup source.');
    RegDeleteKeyIfEmpty(HKLM64, Key);
    Exit;
  end;
  try
    SetupFile := ExpandConstant('{srcexe}');
    Reference := LowerCase(GetSHA256OfFile(SetupFile)) + '|' + SetupFile;
    if not RegWriteStringValue(HKLM64, Key, 'SetupSource', Reference) then
      Log('Could not save the Setup source. Run Setup and select Modify installation to uninstall.');
  except
    Log('Setup source unavailable. Run Setup and select Modify installation to uninstall.');
  end;
end;

function FileOperation(Base, Phase: String): Integer;
var Args: String;
    Code: Integer;
begin
  Args := '-I -B "' + Base + '\Launchers\maintenance_files.py" ' + Phase + ' ' +
    Operation + ' "' + ActivePath + '" "' + DataLocation + '" {#ApprovedManifest}';
  if Exec(Base + '\Runtime\Python\python.exe', Args, Base + '\Application', SW_HIDE, ewWaitUntilTerminated, Code) then
    Result := Code
  else Result := 48;
end;

function UserOperation(Base: String; Backup, Apply: Boolean): Integer;
var P, Args: String;
    Code: Integer;
begin
  if Backup then begin
    P := Base + '\Runtime\Python\python.exe';
    Args := '-I -B "' + Base + '\Launchers\maintenance_check.py" --action ' + Operation +
            ' --state "' + DataLocation + '"';
    if (not Apply) and (Operation = 'reconnect') and (not WizardSilent) then
      Args := Args + ' --confirm-data';
    if Apply then begin
      Args := Args + ' --startup';
      if Trial and (ExpandConstant('{param:TESTSTARTUPFAIL|0}') = '1') then
        Args := Args + ' --test-startup-failure';
    end;
  end else begin
    P := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
    Args := '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' + Base +
        '\Launchers\maintenance_links.ps1" -Action ' + Operation + ' -InstallRoot "' + ActivePath + '"';
    if Trial then Args := Args + ' -Trial';
    if Apply then Args := Args + ' -Apply';
    if (Operation = 'modify') and (StartupPage.SelectedValueIndex = 1) then Args := Args + ' -Startup';
    if WizardIsTaskSelected('desktop') then Args := Args + ' -Desktop';
  end;
  if ExecPortalUser(P,Args,Base + '\Application',Code) then
    Result := Code
  else Result := 48;
end;

function MaintenanceError(Code: Integer): String;
begin
  case Code of
    11,13,41: Result := 'A folder is unexpected or redirected. Check the selected installation.';
    14,15,22: Result := 'A shortcut is unavailable or belongs to another program. Existing unrelated shortcuts were preserved.';
    25: Result := BasicUserError;
    20,31: Result := 'Start Setup normally using the Windows account that installed this portal. Check private data permissions.';
    32: Result := 'The database is running, unsupported or changed during verification. Stop the portal and PostgreSQL first.';
    33: Result := 'The private copy could not be created. Check free space and permissions on the data drive.';
    34: Result := 'The configuration or recovery keys could not be validated.';
    35,37: Result := 'The encrypted recovery backup could not be verified or saved. Check the data folder and keys.';
    36: Result := 'The database schema or login page is incompatible with this release. No database migrations were attempted.';
    58: Result := 'Startup or LAN settings could not be saved. Check Task Scheduler, account permissions and network settings before retrying.';
    59: Result := 'The previous startup settings could not be restored. Check Task Scheduler and run Modify installation again.';
    42: Result := 'This version does not match the selected operation. Upgrade supports reviewed previews 0.3.0 through 0.3.3, 0.5.0, 0.6.0, 0.7.0, 0.7.1 and 0.7.2. Repair and settings changes need the matching 1.0.0 installer.';
    43: Result := 'This installation points to another data folder. No data will be moved.';
    44: Result := 'Application files differ from the approved release. Check the installer or use a matching repair package.';
    45: Result := 'An unfinished operation needs recovery. Preserve all files before trying again.';
    49: Result := 'Switching versions failed. The original application folder is back in place.';
    54,55: Result := 'The new portal could not start. The previous installation was restored. Check the web and database ports before retrying.';
    56: Result := 'Setup could not reconnect this portal. Its retained data has not been replaced. Check the data, permissions and ports before retrying.';
    57: Result := 'Reinstallation cancelled. No data or application files were changed.';
    50: Result := 'Windows could not restore the previous folder automatically. Keep the portal stopped and preserve the previous and replacement folders for recovery.';
    51: Result := 'The application has been switched, but some retired application files need manual inspection.';
    52,53: Result := 'The staging area could not be verified or cleared. Keep the folders for inspection.';
  else
    Result := 'Windows could not complete maintenance. Close any open application files and check permissions.';
  end;
end;

function MoveSlot(Source, Dest: String): Boolean;
var Attempt: Integer;
begin
  Result := False;
  { Windows can keep a recently exited process's working directory open briefly.
    Never replace a destination that appeared while we were waiting. }
  for Attempt := 1 to 41 do begin
    if not Absent(Dest) or not DirExists(Source) or ((GetAttrs(Source) and $400) <> 0) then begin
      Log('Application switch stopped because the source or destination changed.');
      Exit;
    end;
    if RenameFile(Source,Dest) then begin
      if Attempt > 1 then Log('Application folder move succeeded after retry.');
      Result := True;
      Exit;
    end;
    if Attempt = 1 then Log('Waiting up to ten seconds for Windows to release the application folder.');
    if Attempt < 41 then Sleep(250);
  end;
  Log('Application folder move timed out. No existing destination was replaced.');
end;

function PublishSettings(Base: String): Integer;
var Previous: String;
begin
  Previous := ReadPreferences;
  if not SavePreferences(RequestedPreferences) then begin Result := 58; Exit; end;
  Result := UserOperation(Base,False,True);
  if Result <> 0 then
    if not SavePreferences(Previous) then Result := 59;
end;

function ChangeInstallation: Integer;
var Active, Stage, Old, Base, Earlier: String;
    Code: Integer;
    Switched, Reconnecting: Boolean;
begin
  Stage := InstallLocation('');
  Active := ActivePath;
  Reconnecting := Operation = 'reconnect';
  Earlier := '';
  Old := Active + ' - Replaced';
  if Operation = 'upgrade' then Old := Active + ' - Previous';
  Result := 41;
  if (CompareText(ExpandConstant('{app}'), Stage) <> 0) or
     ((Operation <> 'upgrade') and not Absent(Old)) or ((GetAttrs(Stage) and $400) <> 0) then Exit;
  WizardForm.StatusLabel.Caption := 'Checking application ownership, versions and file integrity...';
  Result := FileOperation(Stage,'verify');
  if Result <> 0 then Exit;
  Result := UserOperation(Stage,False,False);
  if Result <> 0 then Exit;
  WizardForm.StatusLabel.Caption := 'Creating and verifying your encrypted backup and testing the database copy...';
  Result := UserOperation(Stage,True,False);
  if Result <> 0 then Exit;
  Log('Encrypted maintenance backup and isolated health checks passed.');
  if not Absent(DataLocation + '\Database\postmaster.pid') then begin Result := 32; Exit; end;
  if Operation = 'modify' then begin
    WizardForm.StatusLabel.Caption := 'Saving startup and network access settings...';
    Result := PublishSettings(Stage);
    Exit;
  end;
  WizardForm.StatusLabel.Caption := 'Applying the verified application changes...';
  Result := 47;
  if (Operation = 'upgrade') and not Absent(Old) then begin
    { Keep the older slot intact until startup and shortcut checks pass. }
    Earlier := Old + ' - Saved ' + GetDateTimeString('yyyymmdd-hhnnss', '-', '-');
    if not Absent(Earlier) or not MoveSlot(Old,Earlier) then Exit;
  end;
  if not Reconnecting then begin
    if not MoveSlot(Active,Old) then begin
      if Earlier <> '' then
        if not MoveSlot(Earlier,Old) then Result := 50;
      Exit;
    end;
  end else if not Absent(Active) then begin Result := 45; Exit; end;
  Switched := False;
  Base := Stage;
  Code := 0;
  if not Absent(DataLocation + '\Database\postmaster.pid') then Code := 32
  else if Trial and (ExpandConstant('{param:TESTROLLBACK|0}') = '1') then Code := 49
  else if Operation <> 'uninstall' then begin
    if MoveSlot(Stage,Active) then begin
      Switched := True;
      Base := Active;
      if not FileExists(Active + '\Application\.local\state-dir.txt') or
         (LowerCase(GetSHA256OfFile(Active + '\Manifest.json')) <> '{#ApprovedManifest}') then begin
        Log('Post-switch manifest or data marker verification failed.');
        Code := 49;
      end;
    end else begin
      Log('Could not move the staged application into the active location.');
      Code := 49;
    end;
  end;
  if (Code = 0) and Switched then begin
    WizardForm.StatusLabel.Caption := 'Starting the installed web server with a private database copy and checking sign-in...';
    Code := UserOperation(Base,True,True);
    if Code = 0 then Log('Post-switch startup and login verified.')
    else Log('Post-switch startup failed with code ' + IntToStr(Code) + '. Rolling back.');
  end;
  if Code = 0 then begin
    if (Operation = 'uninstall') or Reconnecting then Code := PublishSettings(Base)
    else Code := UserOperation(Base,False,True);
    if Code <> 0 then Log('Could not publish shortcuts. Code ' + IntToStr(Code) + '.');
  end;
  if Code <> 0 then begin
    Result := 50;
    if Switched then
      if not MoveSlot(Active,Stage) then Exit;
    if Reconnecting then begin
      Log('Reconnection cancelled. Retained data preserved.');
      Result := 56;
      Exit;
    end;
    if not MoveSlot(Old,Active) then Exit;
    if Earlier <> '' then
      if not MoveSlot(Earlier,Old) then Exit;
    Log('Original application restored. Company data was never switched.');
    if (Code = 54) or (Code = 55) or (Code = 58) or (Code = 59) then Result := Code else Result := 49;
    Exit;
  end;
  Result := 0;
  if (Operation = 'upgrade') or (Operation = 'repair') or (Operation = 'uninstall') then begin
    WizardForm.StatusLabel.Caption := 'Removing verified application files and preserving unrecognized files...';
    Code := FileOperation(Base,'finish');
    if Code = 46 then begin
      SavedFiles := True;
      Log('Changed or unrecognized files preserved in a separate Saved folder.');
    end else if Code <> 0 then Result := 51;
  end;
end;

procedure Maintain;
var Code: Integer;
    Stage, Msg: String;
begin
  Failed := True;
  Stage := InstallLocation('');
  Code := ChangeInstallation;
  { Only the newly extracted, fixed maintenance staging folder may be cleared. }
  if (Code <> 50) and (Code <> 53) and (Stage = ActivePath + ' - Maintenance') and
     (CompareText(ExpandConstant('{app}'), Stage) = 0) and not Absent(Stage) then begin
    if ((GetAttrs(Stage) and $400) <> 0) or
       (not FileExists(Stage + '\Manifest.json')) or
       (LowerCase(GetSHA256OfFile(Stage + '\Manifest.json')) <> '{#ApprovedManifest}') then Code := 52
    else if FileOperation(Stage,'clear') <> 0 then Code := 52
    else if not DelTree(Stage,True,True,True) then Code := 52;
  end;
  if Code <> 0 then begin
    Msg := MaintenanceError(Code);
    Log('Maintenance failed with code ' + IntToStr(Code) + '. ' + Msg);
    if WizardSilent then Exit;
    SuppressibleMsgBox(Msg + #13#10 + 'Company data and recovery keys have been kept.', mbError, MB_OK, IDOK);
    Abort;
  end;
  Completed := True;
  Failed := False;
  Log('Verified maintenance complete: ' + Operation);
end;
