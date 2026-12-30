"""Test the pinned shortcut transaction with dummy files under one private Phase 3F root."""

import ctypes as C
from ctypes import wintypes as W
import hashlib, json, os, re, secrets, shutil, stat, struct, subprocess as sp, threading, time
from pathlib import Path

WORK = Path(__file__).resolve().parents[1] / 'work'
SCRIPT = WORK / 'payload/Launchers/maintenance_links.ps1'
SHA = '9afcedf2fcf46d1190056a0c79c08f723b910c8a8be0cd23c5f25c828c7c5ee0'
PRODUCT = 'Ticket Support System'
k = C.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, W.HANDLE]
k.CreateFileW.restype = W.HANDLE
k.ReadDirectoryChangesW.argtypes = [
    W.HANDLE,
    C.c_void_p,
    W.DWORD,
    W.BOOL,
    W.DWORD,
    C.POINTER(W.DWORD),
    C.c_void_p,
    C.c_void_p,
]
k.ReadDirectoryChangesW.restype = W.BOOL
k.CloseHandle.argtypes = [W.HANDLE]
k.CloseHandle.restype = W.BOOL


def directory(path, share):
    h = k.CreateFileW(str(path), 1, share, None, 3, 0x02000000, None)
    if h == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    return h


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exercise(root):
    shell = root / 'Shell'
    app = root / 'Program Files' / PRODUCT
    state = root / 'ProgramData' / PRODUCT
    temp = root / 'Temp'
    temp.mkdir()
    stage = state.parent / ('TSS-New-' + secrets.token_hex(16))
    links = [
        shell / folder / (name + '.lnk')
        for folder, name in [
            ('Programs', PRODUCT),
            ('Desktop', PRODUCT),
            ('Startup', 'Start ' + PRODUCT),
            ('Programs', 'Uninstall ' + PRODUCT),
        ]
    ]
    for path in links:
        path.parent.mkdir(parents=True, exist_ok=True)
    env = {
        key: val
        for key, val in os.environ.items()
        if key.upper()
        in {
            'SYSTEMROOT',
            'WINDIR',
            'SYSTEMDRIVE',
            'COMSPEC',
            'PROGRAMFILES',
            'PROGRAMFILES(X86)',
            'PROGRAMW6432',
            'PROCESSOR_ARCHITECTURE',
            'PATHEXT',
            'NUMBER_OF_PROCESSORS',
            'OS',
            'USERNAME',
            'USERDOMAIN',
            'COMPUTERNAME',
        }
    }
    windows = Path(os.environ['SystemRoot'])
    ps = windows / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    env.update(
        PATH=os.pathsep.join(map(str, (ps.parent, windows / 'System32', windows))),
        TEMP=str(temp),
        TMP=str(temp),
        USERPROFILE=str(temp),
        APPDATA=str(temp),
        LOCALAPPDATA=str(temp),
        # An inherited module search path must not determine how Setup hashes shortcuts.
        PSModulePath=str(temp / 'Modules'),
        PSModuleAnalysisCachePath=str(temp / 'ModuleAnalysisCache'),
    )

    def invoke(apply=False, action='install', startup=False):
        assert digest(SCRIPT) == SHA and SCRIPT.resolve(strict=True) == SCRIPT
        cmd = [
            ps,
            '-NoProfile',
            '-NonInteractive',
            '-ExecutionPolicy',
            'RemoteSigned',
            '-File',
            SCRIPT,
            '-Action',
            action,
            '-Trial',
            '-InstallRoot',
            app,
        ]
        if action == 'install':
            cmd += ['-Desktop', '-Startup']
        if startup:
            cmd += ['-Startup']
        if apply:
            cmd += ['-Apply']
            if action == 'install':
                cmd += ['-StagedData', stage]
        out = sp.run(
            cmd,
            env=env,
            cwd=root,
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.PIPE,
            timeout=30,
            creationflags=sp.CREATE_NO_WINDOW,
        )
        print('apply' if apply else 'preflight', out.returncode, flush=True)
        return out.returncode

    desktop = shell / 'Desktop' / PRODUCT
    review = desktop / '.local/settings-review/review.sqlite3'
    review.parent.mkdir(parents=True)
    review.write_bytes(b'synthetic')
    assert invoke() == 0 and not app.exists() and not state.exists()
    for name in (
        'state-dir.txt',
        'dev-env.ps1',
        'pgdata/PG_VERSION',
        'user-runtime/.local/dev-env.ps1',
        'user-runtime/.local/pgdata/PG_VERSION',
    ):
        marker = desktop / '.local' / name
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
        assert invoke() == 23
        marker.unlink()
    (desktop / '.portable').mkdir()
    assert invoke() == 24
    (desktop / '.portable').rmdir()
    state.mkdir(parents=True)
    assert invoke() == 12 and review.read_bytes() == b'synthetic'
    state.rmdir()
    print('PASS review workspace, native and portable markers, and existing data preflight', flush=True)
    app.mkdir(parents=True)
    stage.mkdir(parents=True)
    token = secrets.token_bytes(48)
    (stage / 'synthetic.bin').write_bytes(token)
    unrelated = links[1].with_name('Unrelated test link.lnk')
    sentinel = secrets.token_bytes(64)
    unrelated.write_bytes(sentinel)
    for link in links:
        # Conflict is inserted after preflight but before publication.
        assert invoke() == 0
        link.write_bytes(sentinel)
        assert invoke(True) == 15 and link.read_bytes() == unrelated.read_bytes() == sentinel
        assert [p for p in links if p.exists()] == [link] and not state.exists()
        assert (stage / 'synthetic.bin').read_bytes() == token
        assert link.resolve(strict=True) == link
        link.unlink()
    print('PASS Start menu (open and uninstall), desktop and startup late collisions', flush=True)

    # Observe the real rename and delete events, even when they happen between polls.
    events = []
    watcher = directory(shell, 7)
    ready, done = threading.Event(), threading.Event()

    def observe():
        buf = C.create_string_buffer(32768)
        count = W.DWORD()
        while True:
            if not k.ReadDirectoryChangesW(watcher, buf, len(buf), True, 1, C.byref(count), None, None):
                return
            pos = 0
            while pos < count.value:
                advance, action, length = struct.unpack_from('<III', buf, pos)
                path = shell / buf[pos + 12 : pos + 12 + length].decode('utf-16-le')
                if path.name == 'begin.test':
                    ready.set()
                if path.name == 'end.test':
                    done.set()
                    return
                if path in links:
                    events.append((path, action))
                if advance == 0:
                    break
                pos += advance

    thread = threading.Thread(target=observe, daemon=True)
    thread.start()
    try:
        for _ in range(30):
            (shell / 'begin.test').touch()
            if ready.wait(0.1):
                break
            (shell / 'begin.test').unlink(missing_ok=True)
        assert ready.is_set()
        # Deny FILE_SHARE_DELETE only for our private dummy staging directory.
        locked = directory(stage, 3)
        try:
            assert invoke(True) == 22
        finally:
            k.CloseHandle(locked)
    finally:
        (shell / 'end.test').touch()
        done.wait(3)
        k.CloseHandle(watcher)
        thread.join(2)
    assert done.is_set() and not thread.is_alive()
    for p in links:
        actions = [a for item, a in events if item == p]
        assert len(actions) == 2 and actions[0] in (1, 5) and actions[1] == 2, actions
        assert not p.exists()
    assert not state.exists() and (stage / 'synthetic.bin').read_bytes() == token
    assert list(shell.rglob('*.lnk')) == [unrelated] and unrelated.read_bytes() == sentinel
    print('PASS all four links observed, then rolled back after publication failure', flush=True)
    assert invoke() == 0 and invoke(True) == 0
    assert not stage.exists() and (state / 'synthetic.bin').read_bytes() == token
    assert all(p.is_file() and p.stat().st_size > 64 for p in links)
    assert set(shell.rglob('*.lnk')) == set(links + [unrelated]) and unrelated.read_bytes() == sentinel
    print('PASS same-location retry and unrelated link preservation', flush=True)
    assert invoke(True, action='modify') == 0 and not links[2].exists()
    assert invoke(True, action='modify', startup=True) == 0 and links[2].is_file()
    assert invoke(True, action='repair') == 0 and links[2].is_file()
    assert invoke(True, action='upgrade') == 0 and links[2].is_file()
    print('PASS manual and sign-in changes, repair and upgrade preserve startup', flush=True)
    assert invoke(action='uninstall') == 0
    assert set(shell.rglob('*.lnk')) == set(links + [unrelated])
    assert invoke(True, action='uninstall') == 0
    assert list(shell.rglob('*.lnk')) == [unrelated] and unrelated.read_bytes() == sentinel
    assert (state / 'synthetic.bin').read_bytes() == token
    print('PASS uninstall removes only owned links and keeps data', flush=True)
    return {
        'script_sha256': SHA,
        'synthetic_only': True,
        'conflicts_preserved': ['Start menu', 'Desktop', 'Startup', 'Uninstall'],
        'blocked_publication_exit': 22,
        'observed_link_creations': len(links),
        'observed_link_rollbacks': len(links),
        'staging_unchanged_on_failure': True,
        'unrelated_link_unchanged': True,
        'uninstall_kept_data': True,
        'same_folder_retry': True,
    }


def main():
    if not __debug__ or C.windll.shell32.IsUserAnAdmin():
        raise RuntimeError('Requires non-elevated Windows with assertions enabled')
    assert WORK == Path(__file__).absolute().parents[4] / 'deploy/windows/installer/work'
    assert WORK.resolve(strict=True) == WORK
    assert json.loads((WORK / 'approved.json').read_bytes())['Launchers/maintenance_links.ps1'] == SHA
    assert digest(SCRIPT) == SHA
    root = WORK / ('TSS-Trial-' + secrets.token_hex(6))
    root.mkdir()
    try:
        result = exercise(root)
    finally:
        assert (
            root.resolve(strict=True) == root
            and root.parent == WORK
            and re.fullmatch(r'TSS-Trial-[a-f0-9]{12}', root.name)
        )
        assert all(p.name in ('Program Files', 'ProgramData', 'Shell', 'Temp') for p in root.iterdir())
        for folder, dirs, files in os.walk(root):
            for name in dirs + files:
                p = Path(folder) / name
                info = p.lstat()
                assert not (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                assert stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        shutil.rmtree(root)
        assert not root.exists()
        print('Removed only this shortcut trial', flush=True)
    result['test_folder_removed'] = True
    (WORK / 'link_trial.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
