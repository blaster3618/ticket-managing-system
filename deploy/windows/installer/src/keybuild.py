"""Build the installer-only key helper in a private workspace. Run with py -3.11 -B src/keybuild.py."""

import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'work/keybuild'
GO = 'go1.27.5.windows-amd64.zip'
# https://go.dev/dl/?mode=json
GO_SHA = 'd32fac0b088b92c35df5c230fd5e8a71f3b68c5196c5c53dd349cbcb989e1847'
OUT_SHA = '42f4834081b79b377c47ea56794574c6f47555a2de524ee6d0263cd17a10fe9c'
AGE_SHA = '9524968f96e3295ff5366c722aa60270e6833f3e4f6886660558fba34fc377a7'
MOD = """module portal-keygen

go 1.25.0

require filippo.io/age v1.4.0

require (
	filippo.io/hpke v0.4.0 // indirect
	golang.org/x/crypto v0.55.0 // indirect
	golang.org/x/sys v0.47.0 // indirect
)
"""
SUM = """filippo.io/age v1.4.0 h1:1WiolPTPrUqRHJEnqIBkUs31omwmDJTLFwVln7MHorI=
filippo.io/age v1.4.0/go.mod h1:TH/Yr2sSRhCKbaH4XPxpUV0Us8Gv6txYUpiZQWz8Evk=
filippo.io/hpke v0.4.0 h1:p575VVQ6ted4pL+it6M00V/f2qTZITO0zgmdKCkd5+A=
filippo.io/hpke v0.4.0/go.mod h1:EmAN849/P3qdeK+PCMkDpDm83vRHM5cDipBJ8xbQLVY=
golang.org/x/crypto v0.55.0 h1:+KWHjbgOaAQ66dh/YlkZKHlz9ZUlq61AFirAR9ntP8M=
golang.org/x/crypto v0.55.0/go.mod h1:uq0V9dE/fzQuJtbnL+2EhWOE63vo164FY8xqEnV9xis=
golang.org/x/sys v0.47.0 h1:o7XGOvZQCADBQQ4Y7VNq2dRWQR7JmOUW8Kxx4ZsNgWs=
golang.org/x/sys v0.47.0/go.mod h1:4GL1E5IUh+htKOUEOaiffhrAeqysfVGipDYzABqnCmw=
"""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def put(path, data):
    require(path.resolve() == path, 'Unexpected linked output')
    if path.exists():
        require(path.read_bytes() == data, 'Existing build file differs: ' + path.name)
    else:
        with path.open('xb') as out:
            out.write(data)


def build():
    require(os.name == 'nt' and WORK.resolve() == WORK, 'Windows build workspace required')
    WORK.mkdir(parents=True, exist_ok=True)
    archive = WORK / GO
    if not archive.is_file():
        with urllib.request.urlopen('https://dl.google.com/go/' + GO, timeout=180) as src, archive.open('xb') as out:
            shutil.copyfileobj(src, out)
    require(digest(archive) == GO_SHA, 'Unexpected Go archive')
    compiler = WORK / 'go/bin/go.exe'
    if not compiler.exists():
        with zipfile.ZipFile(archive) as z:
            z.extractall(WORK)
    put(WORK / 'main.go', (ROOT / 'src/keygen.go').read_bytes().replace(b'\r\n', b'\n'))
    put(WORK / 'go.mod', MOD.encode())
    put(WORK / 'go.sum', SUM.encode())
    env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'COMSPEC', 'PATHEXT') if k in os.environ}
    env.update(
        GOENV='off',
        GOTOOLCHAIN='local',
        GOOS='windows',
        GOARCH='amd64',
        CGO_ENABLED='0',
        GOWORK='off',
        GOAUTH='off',
        GOPROXY='https://proxy.golang.org',
        GOSUMDB='sum.golang.org',
        PATH=str(WORK / 'go/bin') + ';' + str(Path(os.environ['SystemRoot']) / 'System32'),
    )
    for group, directory in [
        ('GOROOT', 'go'),
        ('GOPATH', 'deps'),
        ('GOMODCACHE', 'deps/pkg/mod'),
        ('GOCACHE', 'cache'),
        ('TMP TEMP GOTMPDIR', 'tmp'),
        ('APPDATA', 'appdata'),
        ('LOCALAPPDATA', 'localappdata'),
        ('HOME USERPROFILE', 'user'),
    ]:
        dest = WORK / directory
        require(dest.resolve() == dest, 'Unexpected build directory')
        dest.mkdir(exist_ok=True, parents=True)
        env.update({key: str(dest) for key in group.split()})
    helper = WORK / 'portal-keygen.exe'
    subprocess.run(
        [
            compiler,
            'build',
            '-mod=readonly',
            '-trimpath',
            '-buildvcs=false',
            '-ldflags=-s -w -buildid=',
            '-o',
            helper,
            '.',
        ],
        env=env,
        cwd=WORK,
        check=True,
    )
    subprocess.run([compiler, 'mod', 'verify'], env=env, cwd=WORK, check=True)
    require(digest(helper) == OUT_SHA, 'Unexpected helper binary')
    return helper


def test(helper, age):
    require(digest(age) == AGE_SHA, 'Unexpected encryption tool')
    code = helper.read_bytes()
    require(
        not re.search(
            rb'AGE-SECRET-KEY-1[A-Z0-9]{58}|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|'
            rb'age1[a-z0-9]{58}|(?i:[a-z]:[\\/]+users[\\/])',
            code,
        ),
        'Private artifact signature',
    )
    for v in (os.environ.get('USERNAME', ''), os.environ.get('COMPUTERNAME', ''), str(ROOT)):
        if len(v) > 5:
            require(all(v.lower().encode(enc) not in code.lower() for enc in ('utf8', 'utf-16le')), 'Local marker')

    def execute(cmd, *, success=True, content=b''):
        out = subprocess.run(cmd, input=content, capture_output=True, timeout=20, cwd=folder)
        require((out.returncode == 0) == success, 'Unexpected command result')
        if cmd[0] == helper:
            require(
                not out.stdout
                and (not out.stderr if success else out.stderr.startswith(b'Could not create both new backup files.')),
                'Unexpected diagnostic',
            )
        return out.stdout

    with TemporaryDirectory(prefix='throwaway-', dir=WORK) as tmp:
        folder = Path(tmp)
        require(folder.parent == WORK and folder.resolve() == folder, 'Bad temporary directory')
        key, recipient = folder / 'private.txt', folder / 'public.txt'
        key2, recipient2 = folder / 'private2.txt', folder / 'public2.txt'
        execute([helper, key, recipient])
        require(re.fullmatch(rb'AGE-SECRET-KEY-1[A-Z0-9]{58}\n', key.read_bytes()), 'Recovery format mismatch')
        require(re.fullmatch(rb'age1[a-z0-9]{58}\n', recipient.read_bytes()), 'Recipient format mismatch')
        originals = (digest(key), digest(recipient))
        execute([helper, key, recipient], success=False)
        execute([helper, key, recipient2], success=False)
        execute([helper, key2, recipient], success=False)
        execute([helper, key2, key2], success=False)
        execute([helper, key2, folder / 'missing/public.txt'], success=False)
        require(not key2.exists() and not recipient2.exists(), 'Partial file left behind')
        require((digest(key), digest(recipient)) == originals, 'Existing file modified')
        execute([helper, key2, recipient2])
        require(digest(key2) != digest(key) and digest(recipient2) != digest(recipient), 'Repeated identity')
        trial = secrets.token_bytes(256)
        blob = execute([age, '-e', '-R', recipient], content=trial)
        require(execute([age, '-d', '-i', key], content=blob) == trial, 'Backup test failed')
        execute([age, '-d', '-i', key2], content=blob, success=False)
    require(not folder.exists(), 'Disposable key cleanup failed')
    print('Verified fresh distinct keys, overwrite/partial refusal, age round trip, wrong-key refusal and cleanup.')


def licenses():
    modules = WORK / 'deps/pkg/mod'
    parts = {}
    for name, source in [
        ('Go 1.27.5', WORK / 'go'),
        ('filippo.io/age v1.4.0', modules / 'filippo.io/age@v1.4.0'),
        ('filippo.io/hpke v0.4.0', modules / 'filippo.io/hpke@v0.4.0'),
        ('golang.org/x/crypto v0.55.0', modules / 'golang.org/x/crypto@v0.55.0'),
        ('golang.org/x/sys v0.47.0', modules / 'golang.org/x/sys@v0.47.0'),
    ]:
        for item in ('LICENSE', 'PATENTS', 'NOTICE'):
            path = source / item
            if item == 'LICENSE' or path.is_file():
                parts.setdefault((item, path.read_bytes()), []).append(name)
    return b'\n'.join(
        ('\n'.join(names) + '\n' + item + '\n\n').encode() + content for (item, content), names in parts.items()
    )


if __name__ == '__main__':
    helper = build()
    test(helper, ROOT / 'bundle/payload/Runtime/Tools/age/age.exe')
    out = ROOT / 'inputs'
    out.mkdir(exist_ok=True)
    put(out / 'keygen-licenses.txt', licenses())
    put(out / 'portal-keygen.exe', helper.read_bytes())
    for filename in ('portal-keygen.exe', 'keygen-licenses.txt'):
        print(filename, digest(out / filename))
