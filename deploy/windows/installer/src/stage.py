"""Build only from the SHA-verified Phase 3A ZIP and the named, reviewed setup components."""

from pathlib import Path, PurePosixPath
from source_brand import source_brand
import hashlib, json, os, re, stat, sys, zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vendor_review import credential_view, host_view

WORK = ROOT / 'work'
DEST = WORK / 'payload'
BASE_SHA = '3951248ada422c8020c100d7abc48d244bae0be94f6d5313cacdcb5c210284ff'
SOURCE = '67136a9a4040c064ea027316e213abb54fa7bdfe'
KEY_SHA = '42f4834081b79b377c47ea56794574c6f47555a2de524ee6d0263cd17a10fe9c'
LICENSE_SHA = '8c39e7b91da0658dcc911f7d3bcd70bcfc079d687bed2d64fafda6b4190c2a8b'
EXTRA = {
    'Launchers/basic-user.ps1': 'src/basic-user.ps1',
    'Launchers/boot-process.ps1': 'src/boot-process.ps1',
    'Launchers/installed-access.ps1': 'src/installed-access.ps1',
    'Launchers/maintenance_check.py': 'src/maintenance_check.py',
    'Launchers/maintenance_files.py': 'src/maintenance_files.py',
    'Launchers/maintenance_links.ps1': 'src/maintenance_links.ps1',
    'Launchers/import_database.py': 'src/import_database.py',
    'Launchers/import_portal.py': 'src/import_portal.py',
    'Launchers/provision.py': 'src/provision.py',
    'Launchers/configure.ps1': 'src/configure.ps1',
    'Launchers/open.ps1': 'src/open.ps1',
    'Launchers/uninstall.ps1': 'src/uninstall.ps1',
    'Runtime/Tools/age/portal-keygen.exe': 'inputs/portal-keygen.exe',
    'Runtime/Tools/age/keygen-licenses.txt': 'inputs/keygen-licenses.txt',
}
SECRET = re.compile(
    rb'AGE-SECRET-KEY-1[0-9A-Z]{58}|-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|'
    rb'gh[pousr]_[0-9A-Za-z]{36,}|github_pat_[a-zA-Z0-9_]{32,}|(?<![a-zA-Z0-9+/])AKIA[A-Z0-9]{16}(?![a-zA-Z0-9+/])|'
    rb'(?i:postgres(?:ql)?://[^:/@\s]+:[^/@\s]{5,}@)'
)
BAD = re.compile(
    r'(?i)(?:^|/)(?:\.git|\.local|\.env[^/]*|\.portable|\.venv|logs|pgdata|backups|'
    r'private-attachments|attachments|recovery|tests|__pycache__)(?:/|$)|(?:^|/)(?:'
    r'backup-(?:recipient|identity)\.txt|first-admin\.txt|mail-settings\.json|portal-logo\.png|state-dir\.txt|'
    r'PG_VERSION|pg_control|postmaster\.pid|[^/]+-env\.ps1)$|'
    r'\.(?:env|pem|key|p12|pfx|age|sqlite3?|backup|dump|log|zip|whl|db|crt|cer|rdp|pyc)$'
)
BRAND = source_brand(SOURCE)
HOST = [v.lower() for v in [str(Path.home()), os.getenv('COMPUTERNAME', ''), os.getenv('USERNAME', '')] if len(v) > 5]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def need(ok, message):
    if not ok:
        raise ValueError(message)


def scan(name, data):
    p = PurePosixPath(name)
    need(
        name == p.as_posix()
        and not p.is_absolute()
        and '..' not in p.parts
        and not BAD.search(name)
        and not any(t in name for t in ('\\', ':', '"', '{', '}', ';', '\n', '\r')),
        'Rejected path ' + name,
    )
    need(not SECRET.search(credential_view(name, data)), 'Credential signature in ' + name)
    low = host_view(name, data, (name.encode() + b'\n' + data).lower())
    need(
        not any(s.encode(enc) in low for s in HOST + [BRAND] for enc in ('utf-8', 'utf-16le')),
        'Host or branding in ' + name,
    )
    if not name.startswith('Runtime/'):
        need(
            not re.search(
                rb'''(?im)^\s*(?:\$env:)?[a-z0-9_]*(?:SECRET_KEY|TOKEN|PASSWORD|PASSWD|API_KEY)'''
                rb'''\s*=\s*["'][^"'\r\n]+['"]|'''
                rb'''[a-z]:[\\/]users[\\/]|[\w.+\-]+@[\w.\-]+\.[a-z]{2,}\b''',
                data,
            ),
            'Review literal value in ' + name,
        )
    if name.endswith('.sql'):
        need(name.startswith('Runtime/PostgreSQL/share/'), 'Non-vendor SQL')


def application(name, data):
    if name == 'Launchers/start-local.ps1':
        text = data.decode('utf-8-sig')
        anchor = '$installRoot = Split-Path -Parent $PSScriptRoot'
        need(text.count(anchor) == 1, 'Unexpected launcher source')
        port = "$configurationRoot = Join-Path $nativeState 'Configuration'"
        hosts = "$env:DJANGO_ALLOWED_HOSTS = 'localhost,127.0.0.1'"
        option = "if ($Lan) { $supervisorArgs += '--lan' }"
        need(all(text.count(part) == 1 for part in (port, hosts, option)), 'Unexpected LAN launcher')
        text = text.replace(
            port,
            port
            + """
if (!$PSBoundParameters.ContainsKey('Port')) {
    $Port = [int][IO.File]::ReadAllText((Join-Path $configurationRoot 'web-port.txt'))
    if ($Port -lt 1024 -or $Port -gt 65535) { throw 'Invalid installed web port.' }
}""",
        )
        text = text.replace(
            hosts,
            hosts
            + r"""
    $address = $null
    if (!$MailWorker -and !$CheckOnly) {
        . (Join-Path $portalRoot 'scripts/lan-addresses.ps1')
        . (Join-Path $PSScriptRoot 'installed-access.ps1')
        $address = Get-InstalledLanAddress $installRoot
        if ($address) {
            $env:DJANGO_ALLOWED_HOSTS += ",$address"
            $env:PORTAL_BASE_URL = "http://${address}:$Port"
        }
    }""",
        )
        text = text.replace(option, "if ($address) { $supervisorArgs += @('--lan', $address) }")
        start = '            & $python -B @supervisorArgs'
        stop = '            $runtimeExit = $LASTEXITCODE'
        need(text.count(start) == text.count(stop) == 1, 'Unexpected supervisor launcher')
        text = text.replace(
            start,
            """            if (!$MailWorker) {
                $env:PORTAL_BOOT_STOP = Get-BootStopRequest $databaseDirectory $logFolder
            }
"""
            + start,
        ).replace(
            stop,
            stop
            + r"""
            if ($runtimeExit -eq 0 -and $env:PORTAL_BOOT_STOP -and (Test-Path -LiteralPath $env:PORTAL_BOOT_STOP)) {
                if ((Get-BootStopRequest $databaseDirectory $logFolder) -ne $env:PORTAL_BOOT_STOP) {
                    throw 'The database changed during shutdown.'
                }
                & "$pg/pg_ctl.exe" -D $databaseDirectory -w -t 45 -m fast stop
                if ($LASTEXITCODE) { throw 'Database shutdown failed.' }
                [IO.File]::Delete($env:PORTAL_BOOT_STOP)
            }""",
        )
        return text.replace(
            anchor,
            """$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if (([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole("""
            """[Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run the portal from an ordinary Windows account.'
}
if ($Lan) { throw 'Select a trusted LAN address in Setup under Modify installation.' }
$env:PSModulePath = "$PSHOME\\Modules"
# Load settings only from this installation, even when started by an existing development shell.
foreach ($item in (Get-ChildItem Env:)) {
    if ($item.Name -match '^(PORTAL_|MAIL_|EMAIL_|SMTP_|DJANGO_|PG[A-Z]|PYTHON|"""
            """PRIVATE_ATTACHMENT_ROOT$|DATABASE_URL$)') {
        [Environment]::SetEnvironmentVariable($item.Name,$null,'Process')
    }
}
""" + anchor,
        ).encode()
    if name == 'Application/scripts/local_runtime.py':
        # Let the boot session drain its own workers and backups before the launcher stops PostgreSQL.
        text = data.decode()
        old = "return production and (getattr(args, 'terminating', False) or stop_request.exists())"
        need(text.count(old) == 1, 'Unexpected supervisor stop check')
        text = text.replace(
            old,
            "if not production:\n"
            "            request = os.environ.get('PORTAL_BOOT_STOP')\n"
            "            return bool(request and Path(request).is_file())\n"
            "        " + old,
        )
        compile(text, name, 'exec')
        return text.encode()
    if name == 'Application/accounts/first_admin.py':
        text = data.decode()
        marker = "        messages.success(request, 'Administrator created."
        need(text.count(marker) == 1, 'Unexpected first-admin source')
        text = text.replace('from django import forms', 'from django import forms\nfrom django.conf import settings')
        text = text.replace(
            marker,
            """        # The account now exists, so the setup code is no longer usable.
        try:
            code = settings.MAIL_CONFIGURATION_FILE.parent / 'first-admin.txt'
            if not code.is_symlink() and hashlib.sha256(code.read_bytes().strip()).hexdigest() == """
            """os.environ['PORTAL_FIRST_ADMIN_SHA256']:
                code.unlink()
        except OSError:
            pass
""" + marker,
        )
        compile(text, name, 'exec')
        return text.encode()
    return data


def stage(zfile):
    need(sha(zfile.read_bytes()) == BASE_SHA, 'Unexpected Phase 3A input')
    need(WORK.resolve() == WORK and DEST.resolve() == DEST, 'Redirected build path')
    DEST.mkdir(exist_ok=True)
    expected = {}

    def add(name, data):
        scan(name, data)
        path = DEST / name
        need(name not in expected and path.resolve() == path and path.is_relative_to(DEST), 'Unsafe file')
        path.parent.mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(path):
            with path.open('xb') as f:
                f.write(data)
        else:
            st = path.lstat()
            need(
                st.st_nlink == 1
                and stat.S_ISREG(st.st_mode)
                and not st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and path.read_bytes() == data,
                'Prior output differs from source ' + name,
            )
        expected[name] = sha(data)

    with zipfile.ZipFile(zfile) as z:
        meta = json.loads(z.read('Manifest.json'))
        need(meta['source_commit'] == SOURCE and not meta['configured'], 'Invalid package')
        members = meta.pop('file_sha256')
        need(
            len(members) == 7780
            and len(z.infolist()) == 7781
            and set(z.namelist()) == set(members) | {'Manifest.json'},
            'Wrong ZIP contents',
        )
        for name, expected_hash in members.items():
            data = z.read(name)
            need(sha(data) == expected_hash, 'Archive member mismatch')
            add(name, application(name, data))
    print(f'Checked all {len(members):,} Phase 3A inputs.', flush=True)
    for name, src in EXTRA.items():
        p = ROOT / src
        need(p.resolve() == p and p.is_file() and p.stat().st_nlink == 1, 'Irregular supplemental input')
        data = p.read_bytes()
        if name.endswith('.exe'):
            need(sha(data) == KEY_SHA, 'Unexpected key generator')
        if name.endswith('licenses.txt'):
            need(sha(data) == LICENSE_SHA, 'Unexpected license file')
        add(name, data)
    meta.update(
        stage='9 - Windows release candidate',
        version='1.0.0',
        input_archive_sha256=BASE_SHA,
        file_sha256=dict(sorted(expected.items())),
    )
    add('Manifest.json', (json.dumps(meta, sort_keys=True, indent=2) + '\n').encode())
    actual = {p.relative_to(DEST).as_posix() for p in DEST.rglob('*') if p.is_file()}
    need(actual == set(expected) and len(actual) == len({n.lower() for n in actual}), 'Unexpected staging artifacts')
    # Content is closed over approved member names. No wildcard can pick up new files.
    from maintenance_files import OLD

    lines = ['#define ApprovedManifest "' + expected['Manifest.json'] + '"']
    lines.append('#define PreviousManifests "' + '|'.join(sorted(OLD)) + '"')
    for name in sorted(expected):
        rel = Path(name)
        target = '{app}' if str(rel.parent) == '.' else '{app}\\' + str(rel.parent)
        lines.append(f'Source: "..\\work\\payload\\{rel}"; DestDir: "{target}"; Flags: ignoreversion')
    (WORK / 'files.iss').write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')
    (WORK / 'approved.json').write_text(json.dumps(expected, sort_keys=True, indent=2), encoding='utf8')
    print('Staged', len(expected), 'explicitly named files. Manifest:', expected['Manifest.json'])


if __name__ == '__main__':
    stage(Path(sys.argv[1]))
