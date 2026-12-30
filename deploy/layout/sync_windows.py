"""Reconcile a protected Windows portal's administration links after a committed release change."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def local(path, directory=False):
    info = path.lstat()
    require(path.is_absolute() and path.resolve(strict=True) == path, 'Use absolute canonical paths')
    require(not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT, 'Unexpected reparse point')
    if directory:
        require(stat.S_ISDIR(info.st_mode), 'Expected an installation directory')
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'Expected an unlinked regular file')
    return path


def pinned(path, expected):
    require(hashlib.sha256(local(path).read_bytes()).hexdigest() == expected.lower(), 'Protected tool changed')


def parse(data):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items), 'Duplicate deployment field')
        return obj

    return json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique)


@contextmanager
def exclusive(path):
    """Open existing locks in the same order and sharing mode as the release controller."""
    local(path)
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes as w

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        create.restype = w.HANDLE
        close = kernel.CloseHandle
        close.argtypes = [w.HANDLE]
        close.restype = w.BOOL
        # GENERIC_READ | GENERIC_WRITE, no sharing, OPEN_EXISTING.
        handle = create(str(path), 0xC0000000, 0, None, 3, 0, None)
        if handle == w.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            close(handle)
    else:
        # Exercise the same non-blocking ownership contract in offline Linux rehearsals.
        import fcntl

        with path.open('r+b') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield


def blocked(root, controls):
    if 'stop.request' in map(str.casefold, os.listdir(root / 'data')):
        return True
    for entry in controls.iterdir():
        if not entry.name.casefold().startswith('change-'):
            continue
        if 'pending' in map(str.casefold, os.listdir(local(entry, True))):
            return True
    return False


def matches(root, admin, portal_hash, data):
    """Only inspect local metadata on unchanged ticks. The guard verifies both releases before publication."""
    layout = parse(local(admin / 'layout.json').read_bytes())
    require(layout['version'] == 1 and layout['profile'] == 'windows', 'Expected Windows administration layout')
    require(Path(layout['root']) == root and layout['tool'] == portal_hash.lower(), 'Wrong installation')
    state = parse(data)
    require(Path(state['State']) == root / 'data' and state['Active'] != state['Previous'], 'Invalid deployment')
    current = True
    for slot, key in (('current', 'Active'), ('previous', 'Previous')):
        target = Path(state[key])
        require(target.parent == root / 'releases' and re.fullmatch('[0-9a-f]{40}', target.name), 'Invalid release')
        saved = Path(layout['paths'][slot])
        require(saved.parent == root / 'releases' and saved.name == layout['commits'][slot], 'Invalid link record')
        require(Path(layout['paths'][slot + '-runtime']) == saved / '.venv', 'Invalid runtime record')
        for folder, expected in (('releases', saved), ('runtime', saved / '.venv')):
            link = local(admin / folder, True) / slot
            require(
                link.is_symlink() and Path(os.readlink(link).removeprefix('\\\\?\\')) == expected, 'Unexpected link'
            )
        current = current and saved == target
    return current


def run(root, tool, *args):
    subprocess.run(
        [sys.executable, '-I', '-B', '-S', tool, *args], cwd=root, check=True, timeout=90, capture_output=True
    )


def sync(root, admin, portal_sha256, guard_sha256, retention_sha256=None):
    local(root, True)
    local(admin, True)
    require(not root.is_relative_to(admin) and not admin.is_relative_to(root), 'Overlapping paths')
    ops = local(root / 'ops', True)
    config = local(root / 'config', True)
    local(root / 'data', True)
    controls = local(ops / 'ReleaseControls-v1', True)
    guard = controls / 'guard.py'
    portal = admin / 'portal.py'
    manifest = local(config / 'deployment.json')
    pinned(portal, portal_sha256)
    pinned(guard, guard_sha256)
    if blocked(root, controls):
        return 'Deferred during maintenance'
    if matches(root, admin, portal_sha256, manifest.read_bytes()):
        return 'Already current'
    with exclusive(ops / 'control.lock'), exclusive(config / 'update.lock'):
        if blocked(root, controls):
            return 'Deferred during maintenance'
        before = local(manifest).read_bytes()
        if matches(root, admin, portal_sha256, before):
            return 'Already current'
        former = parse(local(admin / 'layout.json').read_bytes())['commits']
        pinned(guard, guard_sha256)
        run(root, guard, 'saved', manifest)
        for action in ('refresh', 'check'):
            require(local(manifest).read_bytes() == before and not blocked(root, controls), 'Deployment changed')
            pinned(portal, portal_sha256)
            run(root, portal, action)
        require(local(manifest).read_bytes() == before and matches(root, admin, portal_sha256, before), 'Stale links')
        if retention_sha256:

            def verify():
                require(local(manifest).read_bytes() == before and not blocked(root, controls), 'Deployment changed')
                require(matches(root, admin, portal_sha256, before), 'Stale administration links')

            try:
                helper = local(ops / 'StandardLayout-v1', True) / 'retention.py'
                pinned(helper, retention_sha256)
                runpy.run_path(str(helper))['windows'](root, admin, former, before, verify)
            except Exception as exc:
                # The approved deployment and links remain valid even if retirement needs review.
                raise SystemExit(f'Links refreshed. Review release cleanup ({type(exc).__name__}).') from None
        return 'Refreshed and verified'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--admin', required=True, type=Path)
    parser.add_argument('--portal-sha256', required=True)
    parser.add_argument('--guard-sha256', required=True)
    parser.add_argument('--retention-sha256')
    try:
        print(sync(**vars(parser.parse_args())))
    except OSError as exc:
        if isinstance(exc, BlockingIOError) or getattr(exc, 'winerror', None) in (32, 33):
            print('Deferred while busy')
        else:
            parser.exit(1, 'Check private installation paths and permissions.\n')
    except (ValueError, KeyError, TypeError, subprocess.SubprocessError):
        parser.exit(1, 'Check the approved deployment, tool hashes and administration links.\n')
