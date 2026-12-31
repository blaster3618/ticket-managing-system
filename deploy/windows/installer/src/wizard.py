"""Interactive Inno navigation test. Never invokes the production executable or switches desktops."""

import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess as sp

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'work/wizard'
UI = C.WinDLL('user32', use_last_error=True)
K = C.WinDLL('kernel32', use_last_error=True)
BIN = 'Navigation-TEST-NO-INSTALL.exe'
product = 'Ticket Support System'
version = (ROOT.parents[2] / 'VERSION').read_text(encoding='ascii').strip()


def need(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, text):
    path.write_text(text, encoding='utf-8-sig')


SELFTEST = r'''
procedure StopPortal(Sender: TObject);
begin
  Abort;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := 'TEST ONLY. Installation is disabled.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then Abort;
end;

function PostClick(h: HWND; m, w, l: Integer): Boolean;
  external 'PostMessageW@user32.dll stdcall';

procedure Observe(S: String);
begin
  if not SaveStringToFile(TrialRoot + '\flow.txt', Utf8Encode(S + #13#10), True) then Abort;
end;

procedure CancelButtonClick(CurPageID: Integer; var Cancel, Confirm: Boolean);
begin
  Observe('cancel');
  Cancel := True;
  Confirm := False;
end;

procedure CurPageChanged(CurPageID: Integer);
var Scenario: String;
    Choice: Integer;
begin
  Scenario := ExpandConstant('{param:SCENARIO|none}');
  if CurPageID = wpWelcome then begin
    Observe('welcome');
    Observe('default=' + Operation);
    Observe('default-target=' + IntToStr(TargetPage.SelectedValueIndex));
    if Pos('refuse-',Scenario) = 1 then begin
      Observe('refused=' + Existing);
      PostClick(WizardForm.CancelButton.Handle, 245, 0, 0);
      Exit;
    end;
  end else if CurPageID = ModePage.ID then begin
    Observe('mode');
    Choice := StrToIntDef(ExpandConstant('{param:MODE|0}'),0);
    if ModePage.CheckListBox.Items.Count <> 3 then Abort;
    case Choice of
      0,5: begin
        ModePage.SelectedValueIndex := 0;
        if Choice = 5 then InstallPage.SelectedValueIndex := 1 else InstallPage.SelectedValueIndex := 0;
      end;
      1: ModePage.SelectedValueIndex := 1;
    else begin
      ModePage.SelectedValueIndex := 2;
      if Choice = 6 then ModifyPage.SelectedValueIndex := 0 else ModifyPage.SelectedValueIndex := Choice - 1;
    end;
    end;
    Observe('selected=' + Operation);
  end else if CurPageID = InstallPage.ID then begin
    Observe('install');
  end else if CurPageID = ModifyPage.ID then begin
    Observe('modify-options');
  end else if CurPageID = StartupPage.ID then begin
    Observe('startup=' + IntToStr(StartupPage.SelectedValueIndex));
    if Scenario = 'modify' then StartupPage.SelectedValueIndex := 2;
    if Scenario = 'signin' then StartupPage.SelectedValueIndex := 1;
  end else if CurPageID = AccessPage.ID then begin
    Observe('access=' + IntToStr(AccessPage.SelectedValueIndex));
    if Scenario = 'modify' then AccessPage.SelectedValueIndex := 1;
  end else if CurPageID = AddressPage.ID then begin
    Observe('lan');
    AddressPage.Values[0] := '192.168.1.50';
  end else if CurPageID = TargetPage.ID then begin
    Observe('target');
    TargetPage.SelectedValueIndex := StrToIntDef(ExpandConstant('{param:TARGET|0}'),0);
  end else if CurPageID = DataPage.ID then begin
    Observe('data');
    if Scenario = 'relocated' then DataPage.Values[0] := TrialRoot + '\ProgramData\Relocated data';
    Observe('browse=' + DataPage.Values[0]);
  end else if CurPageID = SourcePage.ID then begin
    Observe('source');
    SourcePage.Values[0] := TrialRoot + '\Native';
  end else if CurPageID = PortPage.ID then begin
    Observe('port');
    if Scenario = 'invalid' then PortPage.Values[0] := '80'
    else PortPage.Values[0] := '18080';
  end else if CurPageID = wpSelectTasks then begin
    Observe('tasks');
    Observe('available=' + IntToStr(WizardForm.TasksList.Items.Count));
  end else if CurPageID = wpReady then begin
    Observe('ready');
    Observe('preferences=' + RequestedPreferences);
    Observe('active=' + ActivePath);
    Observe('directory=' + ExpandConstant('{app}'));
    Observe('launch=' + OpenLocation(''));
    Observe('memo');
    Observe(WizardForm.ReadyMemo.Lines.Text);
    Observe('endmemo');
    PostClick(WizardForm.CancelButton.Handle, 245, 0, 0);
    Exit;
  end else begin
    Observe('unexpected=' + IntToStr(CurPageID));
    PostClick(WizardForm.CancelButton.Handle, 245, 0, 0);
    Exit;
  end;
  PostClick(WizardForm.NextButton.Handle, 245, 0, 0);
end;
'''


def compiler(folder):
    setup = (ROOT / 'src/setup.iss').read_text(encoding='utf8')
    maintenance = (ROOT / 'src/maintenance.iss').read_text(encoding='utf8')
    need(
        'if Maintenance then Maintain else InstallData;' in setup and 'procedure Maintain;' in maintenance,
        'Release maintenance dispatch differs',
    )
    need(
        'WorkingDir: "{code:OpenLocation}"' in setup and '"{code:OpenLocation}\\Launchers\\open.ps1"' in setup,
        'The release Finish button is not bound to the active path',
    )
    need(
        all(
            part in maintenance
            for part in (
                'function MoveSlot(Source, Dest: String)',
                'if RenameFile(Source,Dest)',
                'MoveSlot(Stage,Active)',
                'MoveSlot(Active,Old)',
                'MoveSlot(Old,Active)',
            )
        ),
        'Application slot contract differs',
    )
    need(
        'AppVersion=' + version in setup and "3: Result := 'uninstall';" in setup,
        'Unexpected setup version or operation',
    )
    expected = json.loads((ROOT / 'work/approved.json').read_bytes())['Manifest.json']
    need(digest(ROOT / 'work/payload/Manifest.json') == expected, 'Expected fixture manifest differs')
    source = setup.split('function BootArguments(')[0]
    source = source[: source.index('[Files]')] + (
        '[Files]\nSource: "dummy.txt"; Flags: dontcopy\n#define ApprovedManifest "'
        + expected
        + '"\n'
        + (ROOT / 'work/files.iss').read_text(encoding='utf-8-sig').splitlines()[1]
        + '\n\n'
        + source[source.index('[Code]') :]
    )
    source = re.sub(r'^AppId=.*$', 'AppId=TSS-Testing-' + secrets.token_hex(8), source, flags=re.M)
    source = re.sub(r'^AppName=.*$', 'AppName=TEST ONLY - no installation', source, flags=re.M)
    source = re.sub(r'^AppVerName=.*$', 'AppVerName=Navigation TEST ONLY', source, flags=re.M)
    source = re.sub(r'^SetupMutex=.*$', 'SetupMutex=TSS_Private_Test_' + secrets.token_hex(8), source, flags=re.M)
    source = re.sub(r'^PrivilegesRequired=.*$', 'PrivilegesRequired=lowest', source, flags=re.M)
    source = re.sub(r'^PrivilegesRequiredOverridesAllowed=.*$', 'UseSetupLdr=no', source, flags=re.M)
    source = re.sub(r'^OutputDir=.*$', 'OutputDir=build', source, flags=re.M)
    source = re.sub(r'^OutputBaseFilename=.*$', 'OutputBaseFilename=' + Path(BIN).stem, source, flags=re.M)
    source = re.sub(r'^WelcomeLabel1=.*$', 'WelcomeLabel1=TEST ONLY - disabled installer', source, flags=re.M)
    source = source.replace('or not WizardSilent or', 'or WizardSilent or')
    # The real non-admin trial can only use its default folder. The payload-free navigation
    # test also exercises the interactive browse selection inside this same disposable root.
    guard = 'if Trial and (CompareText(Path, DefaultDataLocation) <> 0) then Exit;'
    need(source.count(guard) == 1, 'Unexpected trial data guard')
    source = source.replace(
        guard,
        "if Trial and (CompareText(Path, DefaultDataLocation) <> 0) and "
        r"(CompareText(Path, TrialRoot + '\ProgramData\Relocated data') <> 0) then Exit;",
    )
    source = source.replace(
        '  if Trial then begin\n    Folder := ExtractFileName(TrialRoot);',
        '  if not Trial or IsAdmin then Exit;\n  if Trial then begin\n    Folder := ExtractFileName(TrialRoot);',
    )
    # Redirect the release's interactive-only default-source discovery into the fake desktop.
    for old, new in (
        ('{userdesktop}', r'{src}\Shell\Desktop'),
        ('{commonpf64}', r'{src}\Program Files'),
        ('{commonappdata}', r'{src}\ProgramData'),
    ):
        source = source.replace(old, new)
    need(
        "if not Trial or IsAdmin then Exit;" in source and 'or WizardSilent or' in source, 'Trial safety check differs'
    )
    # Validate the real invalid-port branch, logging its message instead of showing a blocking dialog.
    warning = "SuppressibleMsgBox('Enter a port number from 1024 to 65535.', mbError, MB_OK, IDOK);"
    need(source.count(warning) == 1, 'Missing invalid port validation')
    obs = SELFTEST[SELFTEST.index('function PostClick') : SELFTEST.index('procedure CancelButtonClick')]
    source = source.replace('function NextButtonClick(', obs + 'function NextButtonClick(')
    source = source.replace(
        warning, "Observe('invalid port rejected'); PostClick(WizardForm.CancelButton.Handle, 245, 0, 0);"
    )
    # Exercise the production preference decision without writing to the Windows registry.
    source += setup[setup.index('function RequestedPreferences:') : setup.index('function MoveSlot(')]
    source += SELFTEST.replace(obs, '')
    for bad in (
        '[Run]',
        'Exec(',
        'ExecAsOriginalUser(',
        'DelTree(',
        'RenameFile(',
        'MoveSlot(',
        'SaveStringToFile(Marker',
        'PrivilegesRequired=admin',
        '{userdesktop}',
        '{commonpf64}',
        '{commonappdata}',
        '#include',
    ):
        need(bad not in source, 'Unexpected active installer operation in self-test')
    write(folder / 'wizard.iss', source)
    write(folder / 'dummy.txt', 'TEST ONLY')
    sp.run(
        [ROOT / 'work/inno/tools/ISCC.exe', '/Q', folder / 'wizard.iss'],
        cwd=folder,
        check=True,
        timeout=60,
        stdin=sp.DEVNULL,
        creationflags=sp.CREATE_NO_WINDOW,
    )
    exe = folder / 'build' / BIN
    need(exe.is_file(), 'No isolated navigation executable')
    return exe


class Startup(C.Structure):
    _fields_ = [
        ('cb', W.DWORD),
        ('lpReserved', W.LPWSTR),
        ('lpDesktop', W.LPWSTR),
        ('lpTitle', W.LPWSTR),
        *[
            (k, W.DWORD)
            for k in (
                'dwX',
                'dwY',
                'dwXSize',
                'dwYSize',
                'dwXCountChars',
                'dwYCountChars',
                'dwFillAttribute',
                'dwFlags',
            )
        ],
        ('wShowWindow', W.WORD),
        ('cbReserved2', W.WORD),
        ('lpReserved2', C.c_void_p),
        ('hStdInput', W.HANDLE),
        ('hStdOutput', W.HANDLE),
        ('hStdError', W.HANDLE),
    ]


class Process(C.Structure):
    _fields_ = [('hProcess', W.HANDLE), ('hThread', W.HANDLE), ('pid', W.DWORD), ('tid', W.DWORD)]


def api(lib, name, result, args):
    fn = getattr(lib, name)
    fn.argtypes = args
    fn.restype = result
    return fn


desktop = api(UI, 'CreateDesktopW', W.HANDLE, [W.LPCWSTR, C.c_void_p, C.c_void_p, W.DWORD, W.DWORD, C.c_void_p])
close = api(UI, 'CloseDesktop', W.BOOL, [W.HANDLE])
create = api(
    K,
    'CreateProcessW',
    W.BOOL,
    [
        W.LPCWSTR,
        W.LPWSTR,
        C.c_void_p,
        C.c_void_p,
        W.BOOL,
        W.DWORD,
        C.c_void_p,
        W.LPCWSTR,
        C.POINTER(Startup),
        C.POINTER(Process),
    ],
)
wait = api(K, 'WaitForSingleObject', W.DWORD, [W.HANDLE, W.DWORD])
kill = api(K, 'TerminateProcess', W.BOOL, [W.HANDLE, W.UINT])
code = api(K, 'GetExitCodeProcess', W.BOOL, [W.HANDLE, C.POINTER(W.DWORD)])
dispose = api(K, 'CloseHandle', W.BOOL, [W.HANDLE])


def run_private(exe, args):
    root = exe.parent
    need(
        exe.name == BIN and root.parent == WORK and re.fullmatch('TSS-Trial-[a-f0-9]{12}', root.name),
        'Unexpected test path',
    )
    name = 'TSS_Private_' + secrets.token_hex(12)
    h = desktop(name, None, None, 0, 0xF01FF, None)
    if not h:
        raise C.WinError(C.get_last_error())
    try:
        si = Startup()
        si.cb = C.sizeof(si)
        si.lpDesktop = name
        si.dwFlags = 1
        si.wShowWindow = 0
        proc = Process()
        command = C.create_unicode_buffer(
            sp.list2cmdline([str(exe), '/TRIAL=1', '/SP-', '/NORESTART', '/LOG=' + str(root / 'test.log'), *args])
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                'SYSTEMROOT',
                'WINDIR',
                'SYSTEMDRIVE',
                'PATHEXT',
                'COMSPEC',
                'PROCESSOR_ARCHITECTURE',
                'OS',
                'NUMBER_OF_PROCESSORS',
                'PROGRAMFILES',
                'PROGRAMW6432',
                'PROGRAMFILES(X86)',
                'COMPUTERNAME',
                'USERNAME',
                'USERDOMAIN',
            }
        }
        scratch = root / 'Temp'
        scratch.mkdir()
        env.update(
            PATH=str(Path(os.environ['SystemRoot']) / 'System32'),
            TEMP=str(scratch),
            TMP=str(scratch),
            APPDATA=str(scratch),
            LOCALAPPDATA=str(scratch),
            USERPROFILE=str(scratch),
        )
        block = C.create_unicode_buffer(
            '\0'.join(k + '=' + v for k, v in sorted(env.items(), key=lambda pair: pair[0].upper())) + '\0'
        )
        if not create(str(exe), command, None, None, False, 0x08000400, block, str(root), C.byref(si), C.byref(proc)):
            raise C.WinError(C.get_last_error())
        try:
            if wait(proc.hProcess, 12000) != 0:
                kill(proc.hProcess, 1)
                wait(proc.hProcess, 3000)
                raise RuntimeError('Wizard timeout in ' + root.name)
            value = W.DWORD()
            need(code(proc.hProcess, C.byref(value)), 'No setup exit status')
            return value.value
        finally:
            dispose(proc.hThread)
            dispose(proc.hProcess)
    finally:
        need(close(h), 'Private desktop did not close')


def scenario(
    exe, mode, target=0, invalid=False, shortcut=False, relocated=False, signin=False, previous=False, refuse=''
):
    op = ('new', 'import', 'upgrade', 'repair', 'uninstall', 'reconnect', 'modify')[mode]
    root = WORK / ('TSS-Trial-' + secrets.token_hex(6))
    need(root.resolve() == root and root.parent == WORK, 'Redirected path')
    root.mkdir()
    for file in exe.parent.iterdir():
        need(file.is_file() and file.name.startswith(exe.stem), 'Unexpected build output')
        shutil.copyfile(file, root / file.name)
    need(digest(root / exe.name) == digest(exe), 'Navigation test copy differs')
    selected = product + (' - Imported' if target or mode == 1 else '')
    app = root / 'Program Files' / selected
    data = root / 'ProgramData' / ('Relocated data' if relocated else selected)
    for path in ('Programs', 'Desktop', 'Startup'):
        (root / 'Shell' / path).mkdir(parents=True)
    if mode == 1:
        marker = root / 'Native/.local/state-dir.txt'
        marker.parent.mkdir(parents=True)
        marker.write_text(str(root / 'NativeState'))
        desktop = root / 'Shell/Desktop' / product
        (desktop / '.local').mkdir(parents=True)
        (desktop / 'manage.py').touch()
        (desktop / '.local/state-dir.txt').write_text(str(root / 'NativeState'))
    if previous:
        old = app.with_name(selected + ' - Previous')
        (old / 'Application/.local').mkdir(parents=True)
        (old / 'Application/.local/state-dir.txt').write_text(str(data))
        shutil.copyfile(ROOT / 'work/payload/Manifest.json', old / 'Manifest.json')
        review = root / 'Shell/Desktop' / product / '.local/settings-review'
        review.mkdir(parents=True)
        (review / 'review.sqlite3').touch()
    if mode == 5:
        (data / 'Attachments').mkdir(parents=True)
        (data / 'Logs').mkdir()
        for name in (
            'Database/PG_VERSION',
            'Database/global/pg_control',
            'Configuration/dev-env.ps1',
            'Configuration/web-port.txt',
            'Recovery/backup-identity.txt',
            'Recovery/backup-recipient.txt',
            'Backups/maintenance/uninstall-20261201T130000Z-0123456789abcdef.age',
        ):
            path = data / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'17\n' if name.endswith('PG_VERSION') else b'age-encryption.org/v1\nTEST ONLY')
    elif mode >= 2:
        (app / 'Application/.local').mkdir(parents=True)
        (data / 'Database').mkdir(parents=True)
        (app / 'Application/.local/state-dir.txt').write_text(str(data))
        if mode in (3, 6):
            shutil.copyfile(ROOT / 'work/payload/Manifest.json', app / 'Manifest.json')
        else:
            (app / 'Manifest.json').write_text('{}')

    if refuse == 'unknown':
        (old / 'Manifest.json').write_text('{}')
    elif refuse == 'mismatch':
        (old / 'Application/.local/state-dir.txt').write_text(str(root / 'ProgramData/Other'))
    elif refuse == 'invalid-backup':
        next((data / 'Backups/maintenance').glob('uninstall-*.age')).write_bytes(b'not an archive')

    def snapshot():
        return {
            p.relative_to(root).as_posix(): digest(p) if p.is_file() else None
            for d in ('Shell', 'Program Files', 'ProgramData', 'Native')
            for p in [root / d, *(root / d).rglob('*')]
            if p.exists()
        }

    before = snapshot()
    case = 'relocated' if relocated else 'invalid' if invalid else 'signin' if signin else op
    if refuse:
        case = 'refuse-' + refuse
    args = ['/MODE=' + str(mode), '/TARGET=' + str(target), '/SCENARIO=' + case]
    if shortcut:
        args.extend(['/MAINTAIN=uninstall', '/PORTAL=imported'])
    rc = run_private(root / exe.name, args)
    trace = (root / 'flow.txt').read_text('utf-8-sig').splitlines()
    info = trace[: trace.index('memo')] if 'memo' in trace else trace
    print(
        op,
        target,
        rc,
        [
            line
            for line in info
            if '=' not in line or line.startswith(('default=', 'selected=', 'unexpected=', 'available='))
        ],
        flush=True,
    )
    need(rc == 2 and trace[-1] == 'cancel', 'Setup did not cancel safely')
    need(snapshot() == before, 'Synthetic source or destination was modified')
    if refuse:
        message = {
            'unknown': 'Setup cannot verify the previous application',
            'mismatch': 'The previous application points to another data folder',
            'invalid-backup': 'The data folder exists or cannot be inspected',
        }[refuse]
        need('default=new' in info and any(s.startswith('refused=' + message) for s in info), 'Unsafe recommendation')
        return case
    need('welcome' in info and ('mode' in info) != shortcut, 'Wrong mode page')
    need(shortcut or 'selected=' + op in trace, 'Wrong selection')
    need(
        ('target' in info) == (mode >= 2)
        and ('source' in info) == (mode == 1)
        and ('port' in info) == (mode <= 1)
        and ('data' in info) == (mode == 5)
        and ('install' in info) == (mode in (0, 5))
        and ('modify-options' in info) == (mode in (2, 3, 4, 6) and not shortcut),
        'Unexpected wizard routing',
    )
    kind = op + (' imported' if target else '') + (' rejected invalid web port' if invalid else '')
    if shortcut:
        kind += ' via Start menu shortcut'
    if relocated:
        kind += ' using relocated data'
    if invalid:
        need('invalid port rejected' in trace and 'ready' not in trace, 'Invalid port advanced')
        return kind
    expected = {4: '', 6: '2|192.168.1.50'}.get(mode, '1|' if signin else '0|')
    need('preferences=' + expected in info, 'Wrong startup or LAN preference for ' + op)
    expected_default = (
        'uninstall' if shortcut else ('new', 'import', 'upgrade', 'repair', 'upgrade', 'reconnect', 'repair')[mode]
    )
    if mode == 5 and relocated:
        expected_default = 'new'  # No application or data remains at either managed default path.
    need('default-target=' + str(target) in trace, 'Unexpected preselected location')
    need('default=' + expected_default in trace, 'Unexpected preselected operation')
    need(
        ('tasks' in trace) == (mode not in (4, 6)) and (mode in (4, 6) or 'available=2' in trace),
        'Unexpected shortcut or startup options',
    )
    need('ready' in trace and 'active=' + str(app) in trace and 'launch=' + str(app) in trace, 'Incorrect launch path')
    need('directory=' + str(app) + (' - Maintenance' if mode >= 2 else '') in trace, 'Incorrect working directory')
    memo = '\n'.join(trace[trace.index('memo') + 1 : trace.index('endmemo')])
    need(str(app) in memo and str(data) in memo, 'Unexpected summary paths')
    need(('Create a desktop shortcut' in memo) == (mode not in (4, 6)), 'Incorrect shortcut summary')
    need(('startup=0' in info) == (mode in (0, 6)), 'Wrong startup defaults')
    need(('access=0' in info) == (mode in (0, 6)) and ('lan' in info) == (mode == 6), 'Wrong LAN options')
    if previous:
        need(' - Previous' in memo and 'preserve' in memo, 'Missing preservation notice')
        kind += ' with previous application'
    if mode == 6:
        need('before sign-in' in memo and '192.168.1.50' in memo, 'Missing boot or LAN setting')
    if mode == 0:
        expected = 'after Windows sign-in' if signin else 'Start manually'
        need(expected in memo and 'This computer only' in memo, 'Unexpected new installation settings')
        if signin:
            kind += ' after sign-in'
    if mode >= 2:
        title = (
            'Upgrade an existing installation',
            'Repair the current installation',
            'Uninstall and keep all data',
            'Reinstall using existing data',
            'Change startup and network access',
        )[mode - 2]
        need(
            title in memo and 'Backups\\maintenance' in memo and 'No database migrations' in memo,
            'Missing maintenance notice',
        )
    else:
        need('http://127.0.0.1:18080/' in memo, 'Invalid portal URL in summary')
    if mode == 1:
        need(str(root / 'Native') in memo and 'remain paused' in memo, 'Missing import details')
    if mode == 4:
        need('Reinstall using existing data' in memo and 'retained data' in memo, 'Data retention notice missing')
    if mode == 5:
        need('browse=' + str(data) in info, 'Wrong selected data folder')
        need('verify the retained data' in memo and 'existing account' in memo, 'Missing Reconnect notice')
    return kind


def main():
    need(not C.windll.shell32.IsUserAnAdmin(), 'Refusing an elevated session')
    need(WORK.resolve() == WORK and ROOT.name == 'installer', 'Unexpected workspace')
    WORK.mkdir(exist_ok=True)
    exe = compiler(WORK)
    passed = [
        scenario(exe, mode, target)
        for mode, target in ((0, 0), (1, 0), (2, 0), (2, 1), (3, 0), (3, 1), (4, 0), (4, 1), (5, 0), (5, 1))
    ]
    passed.append(scenario(exe, 0, invalid=True))
    passed.append(scenario(exe, 0, signin=True))
    passed.append(scenario(exe, 6))
    passed.append(scenario(exe, 6, 1))
    passed.append(scenario(exe, 4, 1, shortcut=True))
    passed.append(scenario(exe, 5, relocated=True))
    passed.append(scenario(exe, 3, relocated=True))
    passed.append(scenario(exe, 0, previous=True))
    passed.append(scenario(exe, 5, previous=True))
    passed.append(scenario(exe, 0, previous=True, refuse='unknown'))
    passed.append(scenario(exe, 0, previous=True, refuse='mismatch'))
    passed.append(scenario(exe, 5, refuse='invalid-backup'))
    need(len(set(passed)) == 22, 'Incomplete wizard coverage')
    result = {
        'version': version,
        'manifest_sha256': digest(ROOT / 'work/payload/Manifest.json'),
        'method': 'Separate non-admin Inno test build driven on private Windows desktops, real wizard page '
        'controls, no payload and installation disabled.',
        'setup_sha256': digest(ROOT / 'src/setup.iss'),
        'maintenance_sha256': digest(ROOT / 'src/maintenance.iss'),
        'paths_summaries_cancellations': passed,
        'unchanged_simulated_folders': True,
        'limitations': [
            'Navigation test only. Production EXE, UAC, install and Finish were not executed by this test.',
            'The invalid port warning dialog was replaced by a log event. The original validation '
            'condition was exercised.',
        ],
    }
    (WORK.parent / 'wizard.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf8')
    print('PASS', len(passed), 'wizard cases on private desktops')


if __name__ == '__main__':
    main()
