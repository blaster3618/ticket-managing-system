"""Retire exactly the displaced rollback slot under the deployment controller's locks.

This module has no standalone delete command. The host supplies a verified transition.
Source and recovery receipts, databases, backups and shared runtimes are never targets.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def regular(path, directory=False):
    info = path.lstat()
    require(not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, 'Reparse point')
    if directory:
        require(stat.S_ISDIR(info.st_mode) and not path.is_mount(), 'Unexpected directory or mount')
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Unexpected link or special file')
    return path


def checked(path, directory=False):
    require(path.is_absolute() and path.resolve(strict=True) == path, 'Non-canonical path')
    return regular(path, directory)


def digest(path):
    with checked(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items), 'Duplicate field')
    return obj


def parse_record(data):
    obj = json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique)
    require(isinstance(obj, dict), 'Expected a record')
    return obj


def record(path):
    return parse_record(checked(path).read_bytes())


def commit(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value), 'Expected a full commit')
    return value


def inventory(folder, windows=False):
    """Verify real files only. Include directory names so untracked subtrees cannot disappear."""
    checked(folder, True)
    source, runtime, directories = {}, {}, set()

    def visit(parent):
        for path in parent.iterdir():
            key = path.relative_to(folder).as_posix()
            venv = windows and (key == '.venv' or key.startswith('.venv/'))
            if stat.S_ISDIR(path.lstat().st_mode):
                regular(path, True)
                if venv:
                    runtime[key + '/'] = None
                else:
                    directories.add(key)
                visit(path)
            else:
                regular(path)
                files = runtime if venv else source
                with path.open('rb') as stream:
                    files[key] = hashlib.file_digest(stream, 'sha256').hexdigest()

    visit(folder)
    expected_dirs = {p.as_posix() for key in source for p in Path(key).parents if p != Path('.')}
    require(directories == expected_dirs, 'Untracked empty directory')
    return source, runtime


def verify_source(folder, receipt, ref, windows=False):
    data = record(receipt)
    require(data['commit'] == ref, 'Wrong receipt')
    files, runtime = inventory(folder, windows)
    expected = {key: value.lower() for key, value in data['sha256' if windows else 'files'].items()}
    require('manage.py' in files and files == expected, 'Source changed')
    return files, runtime


def check_links(root, admin, current, previous, windows):
    checked(root, True)
    checked(admin, True)
    require(not admin.is_relative_to(root) and not root.is_relative_to(admin), 'Overlapping roots')
    layout = record(admin / 'layout.json')
    require(Path(layout['root']) == root and layout['profile'] == ('windows' if windows else 'linux'), 'Wrong host')
    checked(root / 'releases', True)
    for slot, value in (('current', current), ('previous', previous)):
        require(layout['commits'][slot] == commit(value), 'Slots changed')
        folder = checked(root / 'releases' / (value if windows else value[:7]), True)
        link = checked(admin / 'releases', True) / slot
        require(link.is_symlink() and link.resolve(strict=True) == folder, 'Wrong release link')


def remove_verified(folder, snapshot):
    """Only remove inventoried entries. A late addition must survive even during deletion."""
    source, runtime = snapshot
    directories = {Path('.')}
    for name, expected in (source | runtime).items():
        relative = Path(name)
        directories.update(relative.parents)
        if expected is None:
            directories.add(relative)
        else:
            target = folder / relative
            require(digest(target) == expected, 'File changed during removal')
            target.unlink()
    for relative in sorted(directories, key=lambda p: len(p.parts), reverse=True):
        checked(folder / relative, True).rmdir()


def detach(snapshots, private, check, windows=False):
    """Recheck with both slots intact before erasing anything. Never purge a whole staging area."""
    checked(private, True)
    if os.name == 'posix':
        require(not private.stat().st_mode & 0o077, 'Unsafe staging')
    check()
    work = Path(tempfile.mkdtemp(prefix='retiring-' + next(iter(snapshots)).name[:7] + '-', dir=private))
    moved = []
    try:
        for path in snapshots:
            dest = work / path.parent.name
            checked(path, True).rename(dest)
            moved.append((path, dest))
        check()
        # Verify every moved tree before deleting any of them so the entire set can be restored.
        for path, dest in moved:
            require(inventory(dest, windows) == snapshots[path], 'Release changed during staging')
    except BaseException:
        for path, dest in reversed(moved):
            if not os.path.lexists(path):
                dest.rename(path)
        if not any(work.iterdir()):
            work.rmdir()
        raise
    # An interrupted delete leaves only a private, inactive remnant. Never restore a partial tree.
    for path, dest in moved:
        remove_verified(dest, snapshots[path])
    work.rmdir()


def linux_references(root, folders):
    for parent in (root, root / 'ops', root / 'config'):
        for item in checked(parent, True).iterdir():
            if item.is_file():
                data = checked(item).read_bytes()
                require(all(os.fsencode(str(f.relative_to(root))) not in data for f in folders), 'Launcher reference')
    for proc in Path('/proc').glob('[0-9]*'):
        if int(proc.name) in (os.getpid(), os.getppid()):
            continue
        try:
            args = (proc / 'cmdline').read_bytes()
            require(all(os.fsencode(f) not in args for f in folders), 'Running release')
            for entry in (proc / 'cwd', proc / 'exe', *(proc / 'fd').iterdir()):
                try:
                    target = Path(os.readlink(entry))
                except FileNotFoundError:
                    continue
                require(not any(target.is_relative_to(f) for f in folders), 'Open release')
        except (FileNotFoundError, ProcessLookupError):
            continue


def hosted(root, admin, displaced, previous, current, verify):
    """Called after a successful update with start-web.lock still held."""
    ids = {commit(v)[:7] for v in (displaced, previous, current)}
    require(len(ids) == 3, 'Rollback or ambiguous release')
    stale = displaced[:7]
    source = root / 'releases' / stale
    static = checked(root / 'public-static', True) / stale

    def check():
        verify()
        check_links(root, admin, current, previous, False)
        for name in ('current', 'previous'):
            target = (admin / 'runtime' / name).resolve(strict=True)
            require(target.parent == root and target.name.startswith('venv-'), 'Unexpected runtime')
        require((admin / 'static').resolve(strict=True) == static.parent / current[:7], 'Static link changed')

    check()
    receipt = root / 'backups' / ('pre-' + stale) / 'release.json'
    files = verify_source(source, receipt, displaced)
    assets = inventory(static)
    require(assets == inventory(static.parent / previous[:7]), 'Different static assets')
    linux_references(root, (source, static))
    detach({source: files, static: assets}, root / 'staging', check)


def completed(controls, manifest, previous, stale):
    """A rehearsal or failed change must never authorize retirement."""
    candidates = []
    for change in controls.iterdir():
        if not re.fullmatch('change-[0-9a-f]{32}', change.name):
            continue
        names = {p.name.casefold() for p in checked(change, True).iterdir()}
        if 'complete' not in names or names & {'pending', 'aborted', 'restored'}:
            continue
        if checked(change / 'after.json').read_bytes() != manifest:
            continue
        before = checked(change / 'before.json').read_bytes()
        pair = parse_record(before)
        if Path(pair['Active']) != previous or Path(pair['Previous']) != stale:
            continue
        marker = checked(change / 'complete').read_text('utf-8-sig').strip()
        assets = checked(change / 'assets.json').read_bytes()
        require(marker.lower() == hashlib.sha256(assets).hexdigest(), 'Invalid completion marker')
        evidence = parse_record(assets)
        hashes = {'before': hashlib.sha256(before).hexdigest(), 'after': hashlib.sha256(manifest).hexdigest()}
        for key, expected in hashes.items():
            actual = evidence.get(key)
            require(isinstance(actual, str) and actual.lower() == expected, 'Invalid manifest hash')
        candidates.append(hashes['before'].upper())
    require(len(candidates) == 1, 'Missing or ambiguous successful update')
    return candidates[0]


def windows_references(stale):
    if os.name != 'nt':  # Offline cross-platform tests
        return
    import ctypes

    buf = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf))
    require(0 < size < len(buf), 'Missing system directory')
    ps = Path(buf.value) / 'WindowsPowerShell/v1.0/powershell.exe'
    probe = """
    $ErrorActionPreference='Stop'
    $id=$env:PORTAL_RETIRING_COMMIT
    if (Get-CimInstance Win32_Service | Where-Object { $_.PathName -like "*$id*" }) { exit 1 }
    if (Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -like "*$id*" -or $_.CommandLine -like "*$id*"
    }) { exit 1 }
    if (Get-ScheduledTask | ForEach-Object { $_.Actions } | Where-Object {
        "$($_.Execute) $($_.Arguments) $($_.WorkingDirectory)" -like "*$id*"
    }) { exit 1 }
    """
    subprocess.run(
        [ps, '-NoProfile', '-NonInteractive', '-Command', probe],
        env=dict(os.environ, PORTAL_RETIRING_COMMIT=stale.name),
        capture_output=True,
        check=True,
        timeout=35,
    )


def windows(root, admin, former, manifest, verify):
    """Run only after guard approval and link reconciliation under both Windows maintenance locks."""
    now = record(admin / 'layout.json')['commits']
    current, previous, displaced = map(commit, (now['current'], now['previous'], former['previous']))
    if current == displaced and previous == former['current']:
        return  # Rollback exchanges the protected slots.
    require(previous == former['current'] and len({current, previous, displaced}) == 3, 'Unrelated transition')
    old = root / 'releases' / displaced
    keep = root / 'releases' / previous
    ops = checked(root / 'ops', True)
    controls = checked(ops / 'ReleaseControls-v1', True)

    def check():
        verify()
        check_links(root, admin, current, previous, True)
        before_hash = completed(controls, manifest, keep, old)
        receipt = ops / f'release-{displaced}.json'
        tested = ops / f'tested-{displaced}.json'
        proof = record(controls / 'approved' / (before_hash + '.json'))
        pins = [digest(receipt).upper(), digest(tested).upper()]
        require(proof['Previous'] == pins, 'Changed prior approval')
        test = record(tested)
        require(test['commit'] == displaced and test['source'].upper() == pins[0], 'Wrong test receipt')

    check()
    files, env = verify_source(old, ops / f'release-{displaced}.json', displaced, True)
    previous_files, previous_env = inventory(keep, True)
    require(files['requirements.txt'] == previous_files['requirements.txt'], 'Review dependency changes')
    interpreter = '.venv/Scripts/python.exe'
    require(interpreter in env and env.keys() <= previous_env.keys(), 'Unrecognized runtime contents')
    require(env[interpreter] == previous_env[interpreter], 'Interpreter changed')
    windows_references(old)
    detach({old: (files, env)}, ops / 'StandardLayout-v1', check, windows=True)
