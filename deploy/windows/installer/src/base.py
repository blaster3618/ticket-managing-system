from pathlib import Path
import re, stat, os, secrets, socket, shutil, subprocess as sp, json, hashlib, sys, time

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'work'
D = ROOT
PRIOR = ROOT / 'inputs/previous/TicketSupportSetup-0.3.2-preview-x64.exe'
EXE = WORK / 'compiled' / 'TicketSupportSetup-0.3.3-preview-x64.exe'
PRODUCT = 'Ticket Support System'
OLD = ROOT / 'inputs/previous/TicketSupportSetup-0.3.0-preview-x64.exe'
OLD_SHA = '7379d69bd0be4565a00ca480ee37336ba6e23e71cd9bf2f7c94697bdcff94924'
C = ROOT / 'inputs/previous/TicketSupportSetup-0.3.1-preview-x64.exe'
PRIOR_SHA = '1b6c69ef6782fe5fe373898f440f7bae5f0bcd692d3bac4533042ad5cf8ea627'
SHA = (WORK / 'candidate.sha256').read_text().strip() if (WORK / 'candidate.sha256').is_file() else None
KNOWN = {
    EXE: SHA,
    PRIOR: PRIOR_SHA,
    OLD: OLD_SHA,
    C: '73721f8924e682c3cd692111c3bef4215be4b98781e61e2eb8e8efcf62ed3f50',
}


def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def new(exe):
    assert __debug__ and ROOT.name == 'installer' and ROOT.resolve() == ROOT
    assert digest(exe) == KNOWN[exe]
    root = WORK / ('TSS-Trial-' + secrets.token_hex(6))
    assert root.resolve() == root and root.parent == WORK
    root.mkdir()
    (root / 'Temp').mkdir()
    shutil.copyfile(exe, root / exe.name)
    assert digest(root / exe.name) == KNOWN[exe]
    return root


def paths(root):
    return root / 'Program Files' / PRODUCT, root / 'ProgramData' / PRODUCT


def free():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def install(root, port, *more, exe=EXE):
    assert root.parent == WORK and root.resolve() == root and root.name.startswith('TSS-Trial-')
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            'SYSTEMROOT',
            'WINDIR',
            'SYSTEMDRIVE',
            'COMSPEC',
            'USERPROFILE',
            'PROGRAMDATA',
            'HOMEDRIVE',
            'HOMEPATH',
            'APPDATA',
            'LOCALAPPDATA',
            'USERNAME',
            'USERDOMAIN',
            'COMPUTERNAME',
            'PROGRAMFILES',
            'PROGRAMFILES(X86)',
            'PROGRAMW6432',
            'PUBLIC',
            'ALLUSERSPROFILE',
            'PROCESSOR_ARCHITECTURE',
            'PATHEXT',
            'COMMONPROGRAMFILES',
            'COMMONPROGRAMFILES(X86)',
            'COMMONPROGRAMW6432',
            'NUMBER_OF_PROCESSORS',
            'OS',
        }
    }
    win = Path(os.environ['SystemRoot'])
    env.update(
        PATH=';'.join(str(p) for p in [win / 'System32', win, win / 'System32/WindowsPowerShell/v1.0']),
        TEMP=str(root / 'Temp'),
        TMP=str(root / 'Temp'),
    )
    log = root / ('setup-' + secrets.token_hex(3) + '.log')
    assert re.fullmatch('TSS-Trial-[a-f0-9]{12}', root.name) and digest(exe) == KNOWN[exe]
    if not (root / exe.name).exists():
        shutil.copyfile(exe, root / exe.name)
    assert digest(root / exe.name) == KNOWN[exe]
    env.update(PSModuleAnalysisCachePath=str(root / 'Temp/ModuleAnalysisCache'))
    args = [
        root / exe.name,
        '/CURRENTUSER',
        '/TRIAL=1',
        '/VERYSILENT',
        '/SUPPRESSMSGBOXES',
        '/NORESTART',
        '/SP-',
        f'/PORT={port}',
        f'/LOG={log}',
        *more,
    ]
    print('Trial', root.name, log.name, flush=True)
    rc = sp.run(
        args,
        cwd=root,
        env=env,
        stdin=sp.DEVNULL,
        stdout=sp.DEVNULL,
        stderr=sp.DEVNULL,
        timeout=1500,
        creationflags=sp.CREATE_NO_WINDOW,
    ).returncode
    print('Setup returned', rc, flush=True)
    return rc, log


sys.path.insert(0, str(ROOT / 'src'))
import exercise

FLAGS = sp.CREATE_NO_WINDOW


def begin(exe=EXE):
    if not __debug__:
        raise RuntimeError('Enable assertions')
    r = new(exe)
    port = free()
    rc, log = install(r, port, '/TASKS=desktop,startup', exe=exe)
    assert rc == 0 and b'Fresh portal installation verified.' in log.read_bytes()
    app, state = paths(r)
    assert int((state / 'Configuration/web-port.txt').read_text()) == port
    assert not (state / 'Database/postmaster.pid').exists()
    print('Verified successful fresh setup, database stopped', r.name, flush=True)
    return r
