"""Export a reviewed Windows application and backup tools without reading a checkout's working files."""

import argparse
import hashlib
import io
from pathlib import Path, PurePosixPath
import re
import subprocess
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
PAYLOAD = ROOT / 'payload'
REVISION = 'f138cd522371fc952d161f8402ab66874d047b64'
AGE_URL = 'https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-windows-amd64.zip'
AGE_SHA = '127128b0b996b289f83515cf623665c720260cbfbb3546fbf5954e5f50b7b45f'
SCRIPTS = {
    'lan-addresses.ps1',
    'local_runtime.py',
    'recovery.py',
    'restore_data.py',
    'runtime_child.py',
    'runtime_logs.py',
    'weekly_backup.py',
    'windows_processes.py',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def selected(name):
    path = PurePosixPath(name)
    area = path.parts[0]
    if 'tests' in path.parts or path.name.startswith('test_'):
        return False
    if area in ('accounts', 'config', 'mail_integration', 'tickets'):
        return path.suffix == '.py'
    if area == 'templates':
        return path.suffix == '.html'
    if area == 'static':
        return path.suffix in ('.css', '.js')
    if area == 'scripts':
        return len(path.parts) == 2 and path.name in SCRIPTS
    return name in (
        'VERSION',
        'manage.py',
        'requirements.txt',
        'launchers/native-state.ps1',
        'launchers/start-local.ps1',
    )


def source(repo):
    def git(*args, data=None):
        return subprocess.check_output(['git', '-C', str(repo), '--no-optional-locks', *args], input=data)

    # A rename out of the allowlist must still count as removing the old input.
    changes = git('diff', '--name-only', '--no-renames', '-z', REVISION, 'HEAD', '--').decode().split('\0')
    require(
        not any(selected(path) for path in changes if path),
        'Packaged application changed since the reviewed revision. Review and refresh the release pins.',
    )
    entries = git('ls-tree', '-rz', REVISION).split(b'\x00')
    blobs = {}
    for entry in filter(None, entries):
        spec, name = entry.decode().split('\t', 1)
        if selected(name):
            mode, kind, oid = spec.split()
            require(mode in ('100644', '100755') and kind == 'blob', 'Refusing a link or non-file.')
            blobs[name] = oid
    request = ''.join(oid + '\n' for oid in blobs.values()).encode()
    raw = io.BytesIO(git('cat-file', '--batch', data=request))
    result = {}
    for name, oid in blobs.items():
        actual, kind, size = raw.readline().decode().split()
        require(actual == oid and kind == 'blob', 'Git object mismatch')
        data = raw.read(int(size))
        require(raw.read(1) == b'\n' and b'\0' not in data, 'Invalid source input')
        result[name] = data.decode('utf-8')
    require(set('scripts/' + f for f in SCRIPTS) <= set(result), 'Missing runtime scripts')
    return result


def replace_one(text, old, new):
    require(text.count(old) == 1, 'Unexpected source at package substitution')
    return text.replace(old, new)


def neutralize(files):
    # Drop the fallback image and MIME attachment together. Customer-provided photos still work.
    name = 'templates/base.html'
    logo = re.search(r'<img class="brand-logo" src="[^"]+logo-([a-z0-9-]+)\.png[^"]*"[^>]+>', files[name])
    require(logo, 'Review the default logo before changing the source pin')
    old = logo.group(1)
    files[name] = replace_one(files[name], logo.group(0), '<span>Ticket Support</span>')
    name = 'templates/mail_integration/portal_email.html'
    files[name] = replace_one(files[name], '| ' + old.title(), '| Ticket Support')
    files[name], count = re.subn(r'<img src="cid:[^"]+-logo"[^>]*>', '<strong>Ticket Support</strong>', files[name])
    require(count == 1, 'Review the HTML email logo')
    name = 'mail_integration/transport.py'
    text = files[name]
    start = text.index('    mail.get_payload()[-1].add_related(')
    end = text.index('    raw = mail.as_bytes()', start)
    require('logo-' + old + '.png' in text[start:end], 'Unexpected mail attachment')
    files[name] = text[:start] + text[end:]
    name = 'mail_integration/services.py'
    files[name] = replace_one(
        files[name],
        old.title() + ' - SAP B1 Support Portal - Email Verification',
        'Support Portal - Email Verification',
    ).replace(old.title() + ' Support', 'Ticket Support')
    name = 'config/runtime_guard.py'
    files[name] = replace_one(files[name], old + '-portal-', 'ticket-support-portal-')
    name = 'templates/registration/first_admin.html'
    files[name] = replace_one(
        files[name],
        'On the host computer, open <code>.portable/first-admin.txt</code> '
        'in the project folder. Copy the setup code into this form.',
        'Enter the one-time setup code provided on the host computer.',
    )
    name = 'templates/accounts/database_restore.html'
    files[name], count = re.subn(
        r'  <p class="muted">Choose the original key.*?</p>|'
        r'  <p class="muted">Choose the original <code>backup-identity.txt</code>.*?</p>',
        '  <p class="muted">Choose the original <code>backup-identity.txt</code> for this backup. '
        'Keep a secure copy of the key separate from your backups.</p>',
        files[name],
    )
    require(count == 1, 'Unexpected restore guidance')
    require(all(old.casefold() not in s.casefold() for s in files.values()), 'Unreviewed branding')


def adapt_launcher(files):
    # A bare package must never search the desktop or initialize any database.
    name = 'launchers/start-local.ps1'
    s = files[name]
    s = replace_one(s, '    [string]$Runtime = (Split-Path -Parent $PSScriptRoot),\n', '')
    s = replace_one(
        s,
        '$portalRoot = Split-Path -Parent $PSScriptRoot',
        """$installRoot = Split-Path -Parent $PSScriptRoot
$portalRoot = Join-Path $installRoot 'Application'
$Runtime = Join-Path $installRoot 'Runtime'""",
    )
    start = s.index('if ($nativeState) {')
    end = s.index('if (!(Test-Path -LiteralPath $configurationFile', start)
    s = (
        s[:start] + """if (!$nativeState) { throw 'This package is unconfigured. """
        """Windows setup must provision a separate data folder first.' }
if (Test-NativePathWithin -Child $nativeState -Parent $installRoot) { throw 'Data must be outside the installation.' }
$configurationRoot = Join-Path $nativeState 'Configuration'
$configurationFile = Join-Path $configurationRoot 'dev-env.ps1'
$logFolder = Join-Path $nativeState 'Logs'
$databaseDirectory = Join-Path $nativeState 'Database'
$postgresLog = Join-Path $logFolder 'postgres.log'
""" + s[end:]
    )
    s = s.replace('Check the data location or follow docs/native-install.md.', 'Check the configured data folder.')
    s = replace_one(s, '$Runtime/.venv/Scripts/python.exe', '$Runtime/Python/python.exe')
    start = s.index('if ($nativeState) {')
    end = s.index('$launcherLog =', start)
    s = (
        s[:start]
        + """$env:PORTAL_NATIVE_STATE_DIR = $nativeState
$env:PRIVATE_ATTACHMENT_ROOT = Join-Path $nativeState 'Attachments'
$env:PORTAL_BACKUP_AGE = Join-Path $Runtime 'Tools/age/age.exe'
$env:PORTAL_PG_BIN = Join-Path $Runtime 'PostgreSQL/bin'
$env:PORTAL_BACKUP_RECIPIENTS = Join-Path $nativeState 'Recovery/backup-recipient.txt'
$env:PYTHONDONTWRITEBYTECODE = '1'
"""
        + s[end:]
    )
    start = s.index('    $pg = if (')
    end = s.index('    if ($checkCluster -and $env:PGHOST', start)
    s = s[:start] + '    $pg = $env:PORTAL_PG_BIN\n' + s[end:]
    s = s.replace('$checkCluster -and ', '').replace('} elseif ($checkCluster) {', '} else {')
    start = s.index('        if ($env:PORTAL_PG_BIN) {')
    end = s.index('        if ((Test-Path -LiteralPath "$databaseDirectory/postmaster.pid"))', start)
    s = s[:start] + s[end:]
    s = s.replace('& $python ', '& $python -B ')
    files[name] = s
    files['scripts/local_runtime.py'] = files['scripts/local_runtime.py'].replace(
        "sys.executable, '-u'", "sys.executable, '-B', '-u'"
    )


def write(relative, data):
    target = PAYLOAD / relative
    require(target.resolve() == target and target.resolve().is_relative_to(PAYLOAD), 'Unsafe output')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        require(target.is_file() and target.read_bytes() == data, 'Unexpected existing file: ' + relative)
    else:
        with target.open('xb') as f:
            f.write(data)


def stage(repo):
    files = source(repo)
    neutralize(files)
    adapt_launcher(files)
    for name, text in files.items():
        if name.endswith('.py'):
            compile(text, name, 'exec')
        output = 'Launchers/' + name.split('/', 1)[1] if name.startswith('launchers/') else 'Application/' + name
        write(output, text.encode('utf-8'))
    print('Committed runtime sources prepared:', len(files))


def age():
    cache = ROOT / 'work/age/age.zip'
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(AGE_URL, timeout=90) as r:
            data = r.read()
        require(hashlib.sha256(data).hexdigest() == AGE_SHA, 'age download hash mismatch')
        cache.write_bytes(data)
    data = cache.read_bytes()
    require(hashlib.sha256(data).hexdigest() == AGE_SHA, 'age archive hash mismatch')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for f in ('age.exe', 'LICENSE'):
            write('Runtime/Tools/age/' + f, z.read('age/' + f))
        # The setup-only generator contains a published demonstration identity in its help text.
        helper = cache.parent / 'age-keygen.exe'
        generator = z.read('age/age-keygen.exe')
        if not helper.exists():
            with helper.open('xb') as f:
                f.write(generator)
        require(helper.read_bytes() == generator, 'Unexpected key generator in test workspace')
    print('Verified age and license. The setup helper is separate from the payload.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('repo', type=Path, help='Source Git repository, read-only')
    args = parser.parse_args()
    stage(args.repo)
    age()
