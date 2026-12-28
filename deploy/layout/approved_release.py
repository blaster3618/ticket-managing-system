"""Resolve the interpreter root on private Windows hosts with an independent approval guard."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def read_regular(path):
    if not path.is_file() or path.resolve(strict=True) != path or path.stat().st_nlink != 1:
        raise ValueError('Expected a private regular file')
    return path.read_bytes()


def approved(root, guard_sha256):
    """Use the host's approval policy, even for a valid-looking deployment.json."""
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError('Expected the canonical host directory')
    guard = root / 'ops' / 'ReleaseControls-v1' / 'guard.py'
    if hashlib.sha256(read_regular(guard)).hexdigest() != guard_sha256.lower():
        raise ValueError('Check host guard version')
    manifest = root / 'config' / 'deployment.json'
    before = read_regular(manifest)
    result = subprocess.run(
        [sys.executable, '-I', '-B', '-S', guard, 'current'],
        cwd=root,
        timeout=90,
        capture_output=True,
        check=True,
    )
    record = json.loads(before.decode('utf-8-sig'))
    if record != json.loads(result.stdout) or before != read_regular(manifest):
        raise ValueError('Approval and deployment record disagree')
    path = Path(record['Active'])
    if path.parent != root / 'releases' or not re.fullmatch('[0-9a-f]{40}', path.name):
        raise ValueError('Unexpected active release')
    python = path / '.venv' / 'Scripts' / 'python.exe'
    if not python.is_file() or python.resolve(strict=True) != python or path == Path(record['Previous']):
        raise ValueError('Unexpected release pair or interpreter')
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--guard-sha256', required=True)
    args = parser.parse_args()
    try:
        print(approved(args.root, args.guard_sha256))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        parser.exit(1, 'Active release verification failed. Check the private host approval records.\n')
