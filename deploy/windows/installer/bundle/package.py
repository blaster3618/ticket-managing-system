"""Produce a staging ZIP only from the reviewed commit and authenticated vendor inputs."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
import zipfile

import application as app
import postgres as pg
import python_runtime as py
from application import ROOT, PAYLOAD, REVISION, require

sys.path.insert(0, str(ROOT.parent))
from vendor_review import credential_view, host_view

NAME = f'TicketSupport-Phase3A-{REVISION[:7]}-win-x64.zip'
CANDIDATE = ROOT / 'work' / NAME
MANIFEST = 'Manifest.json'
PROHIBITED = {
    '.git',
    '.github',
    '.env',
    '.portable',
    '.local',
    '.venv',
    'private-attachments',
    '__pycache__',
    'pgdata',
    'backups',
    'attachments',
    'configuration',
    'logs',
    'recovery',
    'tests',
    'node_modules',
}
BAD_FILE = re.compile(
    r'(?i)(?:^\.env(?:\..*)?$|^\.pgpass$|^pgpass\.conf$|^mail-settings\.json$|^first-admin\.txt$|'
    r'^backup-(?:recipient|identity)\.txt$|^state-dir\.txt$|^portal-logo\.png$|'
    r'^PG_VERSION$|^pg_control$|^postmaster\.pid$|'
    r'^.*-env\.ps1$|^.*\.(?:age|env|pgpass|pfx|key|pem|p12|crt|cer|dump|backup|sqlite3?|db|log|pyc|zip|whl|rdp)$)'
)
SECRET = re.compile(
    rb'AGE-SECRET-KEY-1[0-9A-Z]{58}|-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|'
    rb'gh[pousr]_[0-9A-Za-z]{36,}|github_pat_[a-zA-Z0-9_]{32,}|(?<![a-zA-Z0-9+/])AKIA[A-Z0-9]{16}(?![a-zA-Z0-9+/])|'
    rb'(?i:postgres(?:ql)?://[^:/@\s]+:[^/@\s]{5,}@)'
)
ASSIGN = re.compile(
    rb'''(?im)^\s*(?:\$env:)?[a-z0-9_]*(?:SECRET_KEY|TOKEN|PASSWORD|PASSWD|API_KEY)\s*=\s*["'][^"'\r\n]+['"]'''
)
HOST = [
    v.casefold()
    for v in (os.environ.get('USERNAME', ''), os.environ.get('COMPUTERNAME', ''), str(Path.home()), str(ROOT))
    if len(v) > 5
]


def inspect(name, data, brand):
    p = PurePosixPath(name)
    require(
        name == p.as_posix()
        and not p.is_absolute()
        and '..' not in p.parts
        and ':' not in name
        and '\\' not in name
        and not any(x.endswith((' ', '.')) for x in p.parts),
        'Unsafe path',
    )
    require(p.parts[0] in ('Application', 'Runtime', 'Launchers') or name == MANIFEST, 'Unexpected root')
    require(
        not (PROHIBITED & {x.lower() for x in p.parts}) and not BAD_FILE.fullmatch(p.name),
        'Private path rejected: ' + name,
    )
    if p.suffix == '.sql':
        require(name.startswith('Runtime/PostgreSQL/share/'), 'Non-vendor SQL rejected')
    if p.suffix == '.gz':
        require(
            name == 'Runtime/Python/Lib/site-packages/django/contrib/auth/common-passwords.txt.gz',
            'Unexpected compressed file',
        )
    combined = name.encode() + b'\n' + data
    lower = host_view(name, data, combined.lower())
    require(
        not any(x.encode(enc) in lower for x in [brand, *HOST] for enc in ['utf-8', 'utf-16le']),
        'Personal or branding marker: ' + name,
    )
    require(
        not SECRET.search(name.encode() + b'\n' + credential_view(name, data)), 'Credential-like content in ' + name
    )
    if not name.startswith('Runtime/'):
        data.decode('utf8')
        require(
            not ASSIGN.search(data)
            and not re.search(
                rb'(?i)[a-z]:[\\/]users[\\/]|userprofile[\\/]|'
                rb'\b[\w.+\-]+@[\w.\-]+\.[a-z]{2,}\b|(?:\b192\.168\.|\b10\.\d+\.\d+\.)',
                data,
            ),
            'Review application configuration or address: ' + name,
        )


def sha(data):
    return hashlib.sha256(data).hexdigest()


def expected(repo):
    files = app.source(repo)
    brand = re.search(r'logo-([a-z0-9-]+)\.png', files['templates/base.html']).group(1)
    app.neutralize(files)
    app.adapt_launcher(files)
    result = {}
    for path, text in files.items():
        name = 'Launchers/' + path.split('/', 1)[1] if path.startswith('launchers/') else 'Application/' + path
        result[name] = sha(text.encode())
    require(files['requirements.txt'].splitlines() == py.LOCK['requirements'], 'Dependencies changed')
    age_zip = ROOT / 'work/age/age.zip'
    require(py.digest(age_zip) == app.AGE_SHA, 'age hash')
    with zipfile.ZipFile(age_zip) as z:
        for f in ['age.exe', 'LICENSE']:
            result['Runtime/Tools/age/' + f] = sha(z.read('age/' + f))
    postgres_zip = pg.CACHE / pg.ARCHIVE
    pg.verify(postgres_zip)
    with zipfile.ZipFile(postgres_zip) as z:
        for entry in z.infolist():
            if entry.is_dir() or not entry.filename.startswith('pgsql/'):
                continue
            name = entry.filename[6:]
            if pg.include(Path(name)):
                result['Runtime/PostgreSQL/' + name] = sha(z.read(entry))
    # Verify against freshly reconstructed vendor files, never trust a staging directory inventory alone.
    archives = [py.acquire(d) for d in [py.LOCK['python'], *py.LOCK['wheels']]]
    with tempfile.TemporaryDirectory(prefix='python-reference-', dir=ROOT / 'work') as tmp:
        folder = Path(tmp)
        require(folder.resolve() == folder and folder.parent == ROOT / 'work', 'Unexpected temporary folder')
        py.stage(folder, archives[0], archives[1:])
        for f in folder.rglob('*'):
            if f.is_file():
                result['Runtime/Python/' + f.relative_to(folder).as_posix()] = py.digest(f)
    return brand, result


def inventory():
    result = {}
    pending = [PAYLOAD]
    while pending:
        folder = pending.pop()
        require(
            folder.resolve() == folder and not folder.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            'Redirected input',
        )
        for file in folder.iterdir():
            st = file.lstat()
            require(not st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, 'Redirected package input')
            if stat.S_ISDIR(st.st_mode):
                pending.append(file)
            else:
                require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, 'Irregular file or hard link')
                result[file.relative_to(PAYLOAD).as_posix()] = file
    return result


def summary(table):
    return {
        'schema': 1,
        'product': 'Ticket Support System',
        'stage': '3A - unconfigured application payload',
        'source_commit': REVISION,
        'platform': 'Windows x64',
        'components': {
            'Python': '3.12.16',
            'PostgreSQL': '17.12-4',
            'age': '1.4.0',
            'python_packages': {w['name']: w['version'] for w in py.LOCK['wheels']},
        },
        'system_prerequisites': ['Microsoft Visual C++ v14 x64 runtime'],
        'configured': False,
        'file_sha256': dict(sorted(table.items())),
    }


def verify_zip(path, brand, table):
    with zipfile.ZipFile(path) as z:
        require(
            len(z.namelist()) == len(table) + 1 and set(z.namelist()) == set(table) | {MANIFEST},
            'Unexpected archive contents',
        )
        require(
            not z.comment and not any(i.extra or i.comment or i.flag_bits & 1 for i in z.infolist()), 'Extra metadata'
        )
        for item in z.infolist():
            data = z.read(item)
            inspect(item.filename, data, brand)
            if item.filename == MANIFEST:
                require(json.loads(data) == summary(table), 'Manifest mismatch')
            else:
                require(sha(data) == table[item.filename], 'Unexpected file content')
    print('ZIP verified per member against the approved sources, including SHA-256 and CRC.')


def package(repo):
    require(ROOT.resolve() == ROOT and (ROOT / 'work').resolve() == ROOT / 'work', 'Unexpected build folder')
    brand, table = expected(repo)
    print('Reference sources verified:', len(table), 'files.', flush=True)
    staged = inventory()
    require(set(staged) == set(table), 'Unexpected or missing file. Aborting packaging.')
    require(len({s.casefold() for s in table}) == len(table), 'Archive name collision')
    require(all(len(s) < 170 for s in table), 'Too long for the Windows install location')
    manifest = (json.dumps(summary(table), indent=2, sort_keys=True) + '\n').encode()
    for name, data in [
        ('Application/.env', b''),
        ('Runtime/Tools/backup-identity.txt', b''),
        ('Application/ordinary.py', b'AGE-SECRET-KEY-1' + b'X' * 58),
        ('Launchers/config.ps1', b'$env:PGPASSWORD = "dummy-rejection-sample"'),
        ('Application/settings.py', brand.encode()),
        ('Application/../unsafe', b''),
    ]:
        try:
            inspect(name, data, brand)
        except ValueError:
            continue
        raise ValueError('Leak-check self-test failed')
    print('Six independent rejection checks passed.', flush=True)
    with tempfile.TemporaryDirectory(prefix='archive-', dir=ROOT / 'work') as tmp:
        temp = Path(tmp) / NAME
        with zipfile.ZipFile(temp, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for name in [MANIFEST, *sorted(table)]:
                data = manifest if name == MANIFEST else staged[name].read_bytes()
                if name != MANIFEST:
                    require(sha(data) == table[name], 'Staged file mismatch: ' + name)
                inspect(name, data, brand)
                info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                info.create_system = 0
                info.external_attr = 32
                z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
        verify_zip(temp, brand, table)
        if CANDIDATE.exists():
            require(py.digest(CANDIDATE) == py.digest(temp), 'Candidate changed. Use a fresh staging folder.')
        else:
            temp.rename(CANDIDATE)
    print('Candidate', NAME, CANDIDATE.stat().st_size, py.digest(CANDIDATE))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('repo', type=Path)
    package(parser.parse_args().repo)
