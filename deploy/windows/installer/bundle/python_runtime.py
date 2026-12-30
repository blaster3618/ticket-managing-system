"""Stage a relocatable Windows x64 Python runtime using only pinned vendor archives."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import json
import os
from pathlib import Path, PureWindowsPath
from shutil import copyfileobj
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parent
WORK = ROOT / 'work/python'
PYTHON = ROOT / 'payload/Runtime/Python'
LOCK = json.loads(Path(__file__).with_name('python-lock.json').read_text(encoding='utf-8'))


def digest(file):
    with file.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def acquire(item):
    url = urlsplit(item['url'])
    if url.scheme != 'https' or url.netloc not in ('files.pythonhosted.org', 'github.com'):
        raise ValueError('Unexpected Python download origin')
    destination = WORK / unquote(url.path.split('/')[-1])
    if destination.resolve().parent != WORK or destination.is_symlink():
        raise ValueError('Unsafe download destination')
    if not destination.exists():
        with urlopen(item['url'], timeout=90) as response, destination.open('xb') as output:
            copyfileobj(response, output)
    if digest(destination) != item['sha256']:
        raise ValueError(f'Checksum mismatch in {destination.name}. Replace the damaged download and retry.')
    return destination


def write(root, name, contents):
    path = PureWindowsPath(name)
    if path.anchor or '..' in path.parts or ':' in name or path.is_reserved() or '\\' in name:
        raise ValueError('Unsafe archive member')
    output = root / path
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream:
        copyfileobj(contents, stream)


def stage(root, python_archive, wheels):
    with tarfile.open(python_archive, 'r:gz') as archive:
        for item in archive:
            if item.isdir():
                continue
            if not item.isfile() or not item.name.startswith('python/'):
                raise ValueError('Unexpected Python archive layout')
            name = item.name.removeprefix('python/')
            if name.startswith(
                (
                    'include/',
                    'libs/',
                    'Scripts/',
                    'Lib/site-packages/',
                    'Lib/ensurepip/',
                    'Lib/venv/',
                    'Lib/idlelib/',
                    'Lib/turtledemo/',
                    'DLLs/_test',
                    'DLLs/_ctypes_test.',
                    'tcl/nmake/',
                )
            ):
                continue
            if any(p in name.split('/') for p in ('tests', '__pycache__', 'demos')):
                continue
            if name.lower().endswith(('.lib', '.pyc', '.pdb', '.sh', '.bat', '.whl', '.ps1')):
                continue
            with archive.extractfile(item) as stream:
                write(root, name, stream)

    # The pinned wheels are already flat. A future wheel using other install schemes needs review.
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                if '.data/' in member.filename or member.filename.endswith(('.pth', '.pyc', 'direct_url.json')):
                    raise ValueError(f'Unexpected installation hook or non-flat wheel in {wheel.name}')
                with archive.open(member) as stream:
                    write(root / 'Lib/site-packages', member.filename, stream)

    # Avoid the registry, PYTHONPATH, current directory and user site-packages, even after relocation.
    (root / 'python312._pth').write_text('.\nDLLs\nLib\nLib/site-packages\n../../Application\n', encoding='ascii')


def check(root):
    probe = """
import importlib.metadata, json, ssl, sqlite3, sys, zoneinfo
from pathlib import Path
import asgiref, axes, django, PIL.Image, psycopg, pypdf, sqlparse, typing_extensions, tzdata, waitress
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
runtime = Path(sys.executable).parent
assert sys.version_info[:3] == (3, 12, 16) and sys.maxsize > 2**32
assert sys.flags.isolated and sys.dont_write_bytecode
assert psycopg.pq.__impl__ == 'binary'
assert zoneinfo.ZoneInfo('Asia/Kuala_Lumpur')
assert Path(sys.path[-1]) == runtime.parents[1] / 'Application'
assert all(Path(p).is_relative_to(runtime) for p in sys.path[:-1])
assert all(importlib.metadata.version(name) == v for name, v in json.loads(sys.argv[1]).items())
print('Isolated CPython', sys.version.split()[0], 'and all locked dependencies verified.')
"""
    versions = {w['name']: w['version'] for w in LOCK['wheels']}
    env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR') if k in os.environ}
    env.update(TEMP=str(WORK), TMP=str(WORK), PYTHONPATH='ignored-by-packaged-python')
    subprocess.run(
        [root / 'python.exe', '-B', '-c', probe, json.dumps(versions)], cwd=WORK, env=env, check=True, timeout=90
    )


def main():
    requirements = (ROOT / 'payload/Application/requirements.txt').read_text(encoding='utf-8').splitlines()
    if requirements != LOCK['requirements']:
        raise ValueError('Application requirements have changed. Review and regenerate the Python lock first.')
    if WORK.resolve() != WORK or PYTHON.resolve() != PYTHON:
        raise ValueError('Build folders must not be redirected')
    WORK.mkdir(parents=True, exist_ok=True)
    PYTHON.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        python_archive, *wheels = pool.map(acquire, [LOCK['python'], *LOCK['wheels']])
    with TemporaryDirectory(dir=WORK, prefix='verify-') as temp:
        if Path(temp).resolve().parent != WORK:
            raise ValueError('Unexpected staging location')
        root = Path(temp) / 'Runtime/Python'
        stage(root, python_archive, wheels)
        check(root)
        if PYTHON.exists():

            def inventory(directory):
                return {p.relative_to(directory): digest(p) for p in directory.rglob('*') if p.is_file()}

            if inventory(root) != inventory(PYTHON):
                raise ValueError('Existing Python payload differs. Start with a clean staging folder.')
        else:
            root.rename(PYTHON)
    check(PYTHON)


if __name__ == '__main__':
    main()
