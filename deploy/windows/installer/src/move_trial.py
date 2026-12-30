"""Run only the exact Inno directory-switch helper on isolated dummy directories."""

import concurrent.futures, hashlib, json, os, re, secrets, shutil, stat, subprocess as sp, sys, time
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
import wizard
from link_trial import directory, k

WORK = SRC.parent / 'work'
MAINT = 'de208d1bfdd8fd6a342e9fe0291a0525bbd4f2f44bdc45a304dd1205f2ef4149'
SETUP = '9791fa4726f54baa3fc60201d667f4ecfc12320242fe12c41157a1e1b196779b'
EXE = 'MoveSlot-TEST-NO-INSTALL.exe'


def compile_test(folder):
    assert wizard.digest(SRC / 'maintenance.iss') == MAINT and wizard.digest(SRC / 'setup.iss') == SETUP
    src = (SRC / 'maintenance.iss').read_bytes().decode('utf8')
    helper = src[src.index('function MoveSlot(') : src.index('function ChangeInstallation:')]
    setup = (SRC / 'setup.iss').read_bytes().decode('utf8')
    attrs = setup[setup.index('function GetAttrs(') : setup.index('function Trial:')]
    test = (
        r"""[Setup]
AppId=MoveSlotTest@ID@
AppName=MoveSlot isolated test
AppVersion=1
SetupMutex=MoveSlotTest@ID@
PrivilegesRequired=lowest
CreateAppDir=no
UseSetupLdr=no
Uninstallable=no
CreateUninstallRegKey=no
CloseApplications=no
RestartApplications=no
OutputDir=build
OutputBaseFilename=MoveSlot-TEST-NO-INSTALL

[Code]
"""
        + attrs
        + helper
        + r"""
function InitializeSetup: Boolean;
var Base, Outcome: String;
begin
  Result := False;
  if IsAdmin or IsAdminInstallMode or not WizardSilent or (ExpandConstant('{param:TRIAL|0}') <> '1') then Exit;
  Base := RemoveBackslashUnlessRoot(ExpandConstant('{src}'));
  if (ExtractFileDir(Base) <> '@ROOT@') or (Length(ExtractFileName(Base)) <> 22) or
     (Copy(ExtractFileName(Base),1,10) <> 'TSS-Trial-') or ((GetAttrs(Base) and $400) <> 0) then Exit;
  if not SaveStringToFile(Base + '\starting.txt', 'starting', False) then Exit;
  if MoveSlot(Base + '\Source',Base + '\Destination') then Outcome := 'moved' else Outcome := 'blocked';
  if not SaveStringToFile(Base + '\result.txt', Outcome, False) then Exit;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then Abort;
end;
"""
    )
    test = test.replace('@ID@', secrets.token_hex(10)).replace('@ROOT@', str(folder).replace("'", "''"))
    assert test.count(helper) == 1 and not any(x in test for x in ('[Files]', '[Run]', 'Exec(', 'DelTree(', '#include'))
    wizard.write(folder / 'test.iss', test)
    sp.run(
        [WORK / 'inno/tools/ISCC.exe', '/Q', folder / 'test.iss'],
        cwd=folder,
        check=True,
        timeout=60,
        stdin=sp.DEVNULL,
        creationflags=sp.CREATE_NO_WINDOW,
    )
    return hashlib.sha256(helper.encode('utf8')).hexdigest()


def case(folder, kind):
    trial = folder / ('TSS-Trial-' + secrets.token_hex(6))
    trial.mkdir()
    assert trial.resolve(strict=True) == trial and trial.parent == folder
    for f in (folder / 'build').iterdir():
        assert f.is_file() and f.name.startswith(Path(EXE).stem)
        shutil.copyfile(f, trial / f.name)
        assert wizard.digest(f) == wizard.digest(trial / f.name)
    source, dest = trial / 'Source', trial / 'Destination'
    source.mkdir()
    original, other = secrets.token_bytes(48), secrets.token_bytes(48)
    (source / 'marker').write_bytes(original)
    if kind == 'existing_destination':
        dest.mkdir()
        (dest / 'marker').write_bytes(other)
    held = directory(source, 3) if kind != 'existing_destination' else None
    start = time.monotonic()
    try:
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            outcome = pool.submit(wizard.run_private, trial / EXE, ['/VERYSILENT', '/SUPPRESSMSGBOXES'])
            if kind in ('temporary_lock', 'destination_during_retry'):
                while not (trial / 'starting.txt').exists() and not outcome.done() and time.monotonic() - start < 7:
                    time.sleep(0.02)
                assert (trial / 'starting.txt').exists()
                time.sleep(0.85)
                assert not outcome.done() and source.is_dir() and not dest.exists()
                if kind == 'destination_during_retry':
                    dest.mkdir()
                    (dest / 'marker').write_bytes(other)
                assert k.CloseHandle(held)
                held = None
            rc = outcome.result()
    finally:
        if held:
            k.CloseHandle(held)
    elapsed = round(time.monotonic() - start, 2)
    assert rc == 1 and (trial / 'result.txt').read_text('utf-8-sig') == (
        'moved' if kind == 'temporary_lock' else 'blocked'
    )
    log = (trial / 'test.log').read_bytes()
    assert (b'Waiting up to ten seconds' in log) == (kind != 'existing_destination')
    if kind == 'temporary_lock':
        assert not source.exists() and (dest / 'marker').read_bytes() == original
        assert b'Application folder move succeeded after retry.' in log
    else:
        assert (source / 'marker').read_bytes() == original
        if kind == 'persistent_lock':
            assert elapsed >= 9.9 and not dest.exists() and b'Application folder move timed out.' in log
        else:
            assert (dest / 'marker').read_bytes() == other and b'source or destination changed.' in log
    print('PASS', kind, elapsed, flush=True)
    return {
        'case': kind,
        'seconds': elapsed,
        'result': 'moved' if kind == 'temporary_lock' else 'blocked',
        'original_bytes_preserved': True,
    }


def main():
    if not __debug__ or wizard.C.windll.shell32.IsUserAnAdmin():
        raise RuntimeError('A standard user with assertions enabled is required.')
    assert (
        WORK == Path(__file__).absolute().parents[4] / 'deploy/windows/installer/work'
        and WORK.resolve(strict=True) == WORK
    )
    folder = WORK / ('MoveSlot-Test-' + secrets.token_hex(6))
    folder.mkdir()
    assert folder.resolve(strict=True) == folder
    # Reuse the private-desktop runner with this process's own, restricted paths.
    wizard.WORK, wizard.BIN = folder, EXE
    try:
        digest = compile_test(folder)
        checks = [
            case(folder, kind)
            for kind in ('existing_destination', 'temporary_lock', 'destination_during_retry', 'persistent_lock')
        ]
        assert wizard.digest(SRC / 'maintenance.iss') == MAINT and wizard.digest(SRC / 'setup.iss') == SETUP
    finally:
        assert (
            folder.parent == WORK
            and folder.resolve(strict=True) == folder
            and re.fullmatch('MoveSlot-Test-[a-f0-9]{12}', folder.name)
        )
        assert all(
            p.name in ('test.iss', 'build') or re.fullmatch('TSS-Trial-[a-f0-9]{12}', p.name) for p in folder.iterdir()
        )
        for base, dirs, files in os.walk(folder):
            for name in dirs + files:
                info = (Path(base) / name).lstat()
                assert not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                assert stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        shutil.rmtree(folder)
        assert not folder.exists()
        print('Removed this test scratch folder', flush=True)
    data = {
        'maintenance_sha256': MAINT,
        'setup_sha256': SETUP,
        'move_slot_sha256': digest,
        'checks': checks,
        'method': 'Exact Inno MoveSlot, GetAttrs and Absent functions with dummy folders and real Windows '
        'locks. Installation disabled.',
        'test_folder_removed': True,
    }
    (WORK / 'move_trial.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
