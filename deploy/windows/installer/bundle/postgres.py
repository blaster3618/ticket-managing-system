"""Stage the clean, pinned PostgreSQL runtime for Windows x64 without starting it."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / 'work' / 'postgres'
DEST = ROOT / 'payload' / 'Runtime' / 'PostgreSQL'
ARCHIVE = 'postgresql-17.12-4-windows-x64-binaries.zip'
URL = 'https://get.enterprisedb.com/postgresql/' + ARCHIVE
# EDB publishes this value at URL + '.sha256'. Review it when changing the version.
SHA256 = 'a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08'
PROGRAMS = (
    'postgres initdb pg_ctl pg_isready pg_controldata psql createdb createuser pg_dump pg_dumpall pg_restore'.split()
)
LIBS = (
    'icudt67 icuin67 icuuc67 libcrypto-3-x64 libiconv-2 libintl-9 liblz4 '
    'libpq libssl-3-x64 libxml2 libxslt libzstd zlib1'
).split()
LICENSES = {'server_license.txt', 'commandlinetools_3rd_party_licenses.txt'}
BIN = {p + '.exe' for p in PROGRAMS} | {p + '.dll' for p in LIBS}


def include(path):
    if path.parent == Path('.'):
        return path.name in LICENSES
    if path.parent == Path('bin'):
        return path.name in BIN
    # Exclude tests, EDB debugging tools and optional Perl, Tcl and Python language bindings.
    if any(
        name in path.name for name in ('test_decoding', 'plugin_debugger', 'pldbgapi', 'plperl', 'pltcl', 'plpython')
    ):
        return False
    if path.parent == Path('lib'):
        return path.suffix == '.dll'
    if path.parent == Path('share'):
        return path.suffix in {'.sql', '.bki', '.txt'} or path.name in {
            'pg_hba.conf.sample',
            'pg_ident.conf.sample',
            'postgresql.conf.sample',
        }
    if path.parent == Path('share/extension'):
        return path.suffix in {'.control', '.sql'}
    if path.parent == Path('share/tsearch_data'):
        return path.suffix == '.stop' or path.name == 'unaccent.rules'
    return path.parts[:2] in {('share', 'timezone'), ('share', 'timezonesets')}


def verify(archive):
    with archive.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != SHA256:
            raise ValueError('PostgreSQL vendor archive checksum mismatch')


def main():
    archive = CACHE / ARCHIVE
    if os.name != 'nt' or any(p.resolve() != p for p in (archive, DEST)):
        raise ValueError('Use a Windows staging directory without redirected paths')
    if os.path.lexists(DEST):
        raise FileExistsError('Use a fresh output directory for PostgreSQL')
    CACHE.mkdir(parents=True, exist_ok=True)
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        work = Path(tmp)
        if not archive.exists():
            part = work / ARCHIVE
            with urllib.request.urlopen(URL, timeout=120) as response, part.open('xb') as f:
                shutil.copyfileobj(response, f)
            verify(part)
            part.rename(archive)
        verify(archive)
        stage = work / 'PostgreSQL'
        with zipfile.ZipFile(archive) as z:
            for entry in z.infolist():
                if entry.is_dir() or not entry.filename.startswith('pgsql/'):
                    continue
                path = Path(entry.filename.removeprefix('pgsql/'))
                if path.anchor or '..' in path.parts or ':' in str(path):
                    raise ValueError('Invalid vendor archive path')
                if include(path):
                    target = stage / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(entry) as src, target.open('xb') as dst:
                        shutil.copyfileobj(src, dst)
        for name in (*LICENSES, 'share/postgres.bki', 'share/extension/plpgsql.control', 'lib/plpgsql.dll'):
            if not (stage / name).is_file():
                raise ValueError(f'Missing PostgreSQL file {name}')
        env = {'SystemRoot': os.environ['SystemRoot'], 'PATH': str(Path(os.environ['SystemRoot']) / 'System32')}
        for program in PROGRAMS:
            exe = stage / 'bin' / (program + '.exe')
            output = subprocess.check_output([exe, '--version'], env=env, cwd=stage, timeout=20, text=True)
            if '(PostgreSQL) 17.12' not in output:
                raise ValueError(f'Unexpected PostgreSQL version for {program}')
        stage.rename(DEST)
    print('PostgreSQL 17.12 x64 staged with verified vendor checksum and executable versions.')


if __name__ == '__main__':
    main()
