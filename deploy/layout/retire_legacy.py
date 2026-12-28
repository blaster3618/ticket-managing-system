"""Move explicitly retired releases while the operator holds the host maintenance locks.

The vault must be a private, administrator-controlled folder on the same volume.
This tool preserves existing release directories, environments and approval records.
It never runs code from a release. Restore before invoking historic maintenance tools.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_path(path, *, file=False):
    require(path.is_absolute() and '..' not in path.parts, 'An absolute, canonical path is required')
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        require(not linked(info), f'Linked path: {item}')
        if file and item == path:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, f'Unexpected file: {item}')
        else:
            require(stat.S_ISDIR(info.st_mode), f'Expected a directory: {item}')
    require(path.resolve(strict=True) == path, f'Unexpected alias: {path}')


def linked(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items), 'Duplicate key in record')
    return obj


def record(file):
    check_path(file, file=True)
    data = file.read_bytes()
    obj = json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique)
    require(isinstance(obj, dict), 'Expected an object in the control file')
    return obj, hashlib.sha256(data).hexdigest()


def commit(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value), 'Use a full lowercase commit ID')
    return value


def source_info(folder, receipt, ref):
    check_path(folder)
    proof, stamp = record(receipt)
    require(proof.get('commit') == ref, 'Receipt does not identify this release')
    expected = proof.get('sha256')
    require(isinstance(expected, dict) and 'manage.py' in expected, 'Missing source inventory')
    observed = {}
    environment = hashlib.sha256()
    count = 0
    size = 0

    def walk(directory):
        nonlocal count, size
        with os.scandir(directory) as entries:
            for item in sorted(entries, key=lambda entry: entry.name):
                path = Path(item.path)
                info = item.stat(follow_symlinks=False)
                require(not linked(info), f'Linked item: {path}')
                name = path.relative_to(folder).as_posix()
                if stat.S_ISDIR(info.st_mode):
                    if name.startswith('.venv/'):
                        environment.update(b'd' + name.encode() + b'\0')
                    walk(path)
                    continue
                require(stat.S_ISREG(info.st_mode) and info.st_nlink <= 1, f'Unexpected file: {path}')
                count += 1
                size += info.st_size
                if name.startswith('.venv/'):
                    # Native directory rename preserves the exact environment. Detect accidental
                    # inventory drift without opening thousands of third-party files.
                    environment.update(f'f{name}\0{info.st_size}:{info.st_mtime_ns}\0'.encode())
                else:
                    with path.open('rb') as stream:
                        require(os.fstat(stream.fileno()).st_nlink == 1, 'Hard-linked source')
                        observed[name] = hashlib.file_digest(stream, 'sha256').hexdigest()

    walk(folder)
    require(observed == expected, f'Source mismatch: {ref}')
    return {'receipt': stamp, 'environment_metadata': environment.hexdigest(), 'files': count, 'bytes': size}


def move(src, dst):
    require(not os.path.lexists(dst), f'Occupied destination: {dst}')
    src.rename(dst)


def run(action, root, vault, commits):
    require(action in ('plan', 'archive', 'verify', 'restore'), 'Unknown action')
    refs = sorted(commit(value) for value in commits)
    require(refs and len(set(refs)) == len(refs), 'Specify each release once')
    releases = root / 'releases'
    check_path(releases)
    check_path(vault)
    require(not root.is_relative_to(vault) and not vault.is_relative_to(root), 'Use a separate vault')
    require(vault.stat().st_dev == releases.stat().st_dev, 'Vault must be on the release volume')
    if os.name != 'nt':
        require(not vault.stat().st_mode & 0o077, 'Use a private vault')
    state = root / 'config' / 'deployment.json'
    deployment, stamp = record(state)
    current = set()
    for key in ('Active', 'Previous'):
        value = deployment.get(key)
        require(isinstance(value, str), 'Missing deployment pointer')
        path = Path(value)
        require(path.parent == releases, 'Unexpected release path')
        check_path(path)
        current.add(commit(path.name))
    require(len(current) == 2 and current.isdisjoint(refs), 'Protect the active and rollback releases')

    manifest = vault / 'retirement.json'
    exists = os.path.lexists(manifest)
    require(exists or action in ('plan', 'archive'), 'Missing retirement manifest')
    contents = {p.name for p in vault.iterdir()}
    require(contents <= {*refs, manifest.name} if exists else not contents, 'Unexpected vault contents')
    moves = []
    inventories = {}
    for ref in refs:
        original, stored = releases / ref, vault / ref
        saved = os.path.lexists(stored)
        require(os.path.lexists(original) != saved, f'Missing release or collision: {ref}')
        src, dst = (stored, original) if saved else (original, stored)
        inventories[ref] = source_info(src, root / 'ops' / f'release-{ref}.json', ref)
        if saved == (action == 'restore'):
            moves.append((src, dst))
    index = {'version': 1, 'root': str(root), 'vault': str(vault), 'releases': inventories}
    if exists:
        require(record(manifest)[0] == index, 'Inventory differs from retirement manifest')
    if action == 'verify':
        require(len(moves) in (0, len(refs)), 'Partial move. Review before resuming archive or restore.')
    if action == 'archive' and not exists:
        with manifest.open('x', encoding='utf-8') as stream:
            json.dump(index, stream, indent=2, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
    if action in ('archive', 'restore'):
        completed = []
        try:
            for src, dst in moves:
                require(record(state)[1] == stamp, 'Deployment changed')
                move(src, dst)
                completed.append((src, dst))
            require(record(state)[1] == stamp and record(manifest)[0] == index, 'Control record changed')
        except BaseException:
            for src, dst in reversed(completed):
                move(dst, src)
            raise
    for ref, details in inventories.items():
        location = 'archived' if (vault / ref).is_dir() else 'in releases'
        print(f'{ref} {location}, {details["files"]} files, {details["bytes"]} bytes')
    print(f'{action} OK')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'archive', 'verify', 'restore'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--vault', type=Path, required=True)
    parser.add_argument('--commit', action='append', required=True)
    args = parser.parse_args()
    try:
        run(args.action, args.root, args.vault, args.commit)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'Retirement stopped: {exc}\n')


if __name__ == '__main__':
    main()
