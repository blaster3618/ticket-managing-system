"""Read a stopped, trusted native portal. Only the private staging directory is writable."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import provision as p

FOLDERS = ('Database', 'Configuration', 'Recovery', 'Backups', 'Attachments', 'Logs')
STEP = 'checking the selected installation'


def check(value):
    if not value:
        raise ValueError('Import verification failed')


def step(label):
    global STEP
    STEP = label
    print('Checking ' + label, flush=True)


def regular(path, directory=False):
    info = path.lstat()
    check(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    check(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return path


def canonical(path):
    check(path.is_absolute() and re.fullmatch(r'[a-zA-Z]:', path.drive))
    p.regular_path(path)
    return path


def read(path):
    check(regular(path).stat().st_size <= 128 * 1024)
    return path.read_text(encoding='utf-8-sig')


def fingerprint(path):
    with regular(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def files(base):
    for path in regular(base, True).iterdir():
        if stat.S_ISDIR(path.lstat().st_mode):
            yield from files(path)
        else:
            yield regular(path)


def copy_checked(original, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    check(target.resolve() == target)
    digest = fingerprint(original)
    with original.open('rb') as source, target.open('xb') as output:
        shutil.copyfileobj(source, output, 1024 * 1024)
    check(fingerprint(target) == digest)
    return digest


def locate(root, state, trial):
    canonical(root)
    if (root / 'Application/manage.py').is_file():
        root = canonical(root / 'Application')
    marker = regular(canonical(root / '.local/state-dir.txt'))
    lines = read(marker).splitlines()
    check(len(lines) == 1 and lines[0].strip() == lines[0] and len(lines[0]) < 4096)
    source = canonical(Path(lines[0]))
    if trial:
        base = p.ROOT.parent.parent
        check(re.fullmatch('TSS-Trial-[a-f0-9]{12}', base.name))
        check(root.is_relative_to(base) and source.is_relative_to(base) and state.is_relative_to(base))
    for a in (root, source):
        for b in (p.ROOT, state):
            check(not a.is_relative_to(b) and not b.is_relative_to(a))
    check(not root.is_relative_to(source) and not source.is_relative_to(root))
    regular(root / 'manage.py')
    step('application version and native storage')
    for module in ('accounts', 'tickets', 'mail_integration'):
        folder = Path(module) / 'migrations'
        names = {f.name for f in (p.APP / folder).glob('[0-9]*.py')}
        check(names and names == {f.name for f in canonical(root / folder).glob('[0-9]*.py')})
    version = 'Native, matching migration set'
    manifest = root.parent / 'Manifest.json'
    if root.name == 'Application' and manifest.is_file():
        check(regular(manifest).stat().st_size < 8 * 1024 * 1024)
        meta = json.loads(manifest.read_bytes())
        check(meta['product'] == 'Ticket Support System' and meta['platform'] == 'Windows x64')
        check(re.fullmatch(r'\d+\.\d+\.\d+(-preview)?', meta['version']))
        version = meta['version']
    for name in FOLDERS:
        regular(source / name, True)
    mode = source / 'Configuration/open-mode.txt'
    if os.path.lexists(mode):
        check(read(mode).strip().lower() == 'native')
    offline(source)
    return source, marker, version


def offline(source):
    cluster = source / 'Database'
    check(read(cluster / 'PG_VERSION').strip() == '17')
    for name in ('postmaster.pid', 'standby.signal', 'recovery.signal', 'backup_label'):
        check(not os.path.lexists(cluster / name))
    check(not any(regular(cluster / 'pg_tblspc', True).iterdir()))


def settings(source, original=None, marker=None, extra=None):
    from mail_integration.configuration import MAIL_KEYS
    allowed = set(MAIL_KEYS) | {'PGHOST', 'PGHOSTADDR', 'PGPORT', 'PGUSER', 'PGPASSWORD', 'PGDATABASE',
        'PORTAL_UPDATE_REPOSITORY', 'PORTAL_UPDATE_PUBLIC_KEY', 'PORTAL_UPDATE_AUTOMATIC',
        'DJANGO_SECRET_KEY', 'DJANGO_SETTINGS_MODULE', 'DJANGO_ALLOWED_HOSTS', 'DJANGO_DEBUG',
        'PORTAL_MAIL_PAUSED', 'PYTHONDONTWRITEBYTECODE', 'PORTAL_FIRST_ADMIN_SHA256'}
    config = source / 'Configuration'
    result = {}
    for filename in ('dev-env.ps1', 'mail-env.ps1', 'backup-env.ps1'):
        file = config / filename
        if filename != 'dev-env.ps1' and not os.path.lexists(file):
            continue
        for line in read(file).splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            match = re.fullmatch(r'\s*\$env:([a-zA-Z_0-9]+)\s*=\s*(.+?)\s*', line, re.I)
            check(match)
            key, literal = match[1].upper(), match[2]
            # The packaged launcher supplies these locations. Never evaluate source PowerShell.
            if key in ('PORTAL_NATIVE_STATE_DIR', 'PRIVATE_ATTACHMENT_ROOT', 'PORTAL_BACKUP_AGE'):
                continue
            check(key in allowed or key == 'PORTAL_BACKUP_RECIPIENTS')
            if re.fullmatch(r"'(?:[^']|'')*'", literal):
                value = literal[1:-1].replace("''", "'")
            elif re.fullmatch(r'"[^"$\x60]*"', literal):
                value = literal[1:-1]
            elif literal.isdecimal():
                value = literal
            elif key == 'DJANGO_SECRET_KEY' and re.fullmatch(
                    r'Get-Content\s+-LiteralPath\s+[\x27"]?(?:\.local[\\/])?django-secret\.txt[\x27"]?', literal, re.I):
                check(marker and extra is not None)
                # The documented Get-Content path resolves from the original application root.
                location = marker.parent if '.local' in literal.lower() else marker.parent.parent
                secret = canonical(location / 'django-secret.txt')
                extra[secret] = fingerprint(secret)
                value = read(secret).strip()
                check(fingerprint(secret) == extra[secret])
            else:
                raise ValueError('Unsupported expression')
            check(not re.search(r'[\x00-\x1f\u2018-\u201b]', value))
            if key == 'PORTAL_BACKUP_RECIPIENTS':
                check(Path(value) == (original or source) / 'Recovery/backup-recipient.txt')
            else:
                result[key] = value
    check(result['PGHOST'] in ('127.0.0.1', 'localhost') and result.get('PGHOSTADDR', '127.0.0.1') == '127.0.0.1')
    check(result.get('DJANGO_SETTINGS_MODULE', 'config.pilot') == 'config.pilot')
    check(1 <= int(result['PGPORT']) <= 65535 and result['PGPASSWORD'] and result['DJANGO_SECRET_KEY'])
    for key in ('PGDATABASE', 'PGUSER'):
        check(re.fullmatch('[A-Za-z_][A-Za-z_0-9-]{0,62}', result[key]))
    result['PGHOST'] = result['PGHOSTADDR'] = '127.0.0.1'
    mail = {k:v for k,v in result.items() if k in MAIL_KEYS}
    # The generated loopback URL belongs to the old launcher, not to the mailbox.
    web = config / 'web-port.txt'
    if marker is not None and web.is_file() and mail.get('PORTAL_BASE_URL') == f'http://{p.HOST}:{read(web).strip()}':
        del mail['PORTAL_BASE_URL']
    return result, mail


def write_env(path, values):
    # All names are allowlisted and values are written as inert single-quoted literals.
    with path.open('x', encoding='utf-8-sig') as f:
        for key, value in values.items():
            check(re.fullmatch('[A-Z_0-9]+', key) and not re.search(r'[\x00-\x1f\u2018-\u201b]', value))
            f.write("$env:" + key + " = '" + value.replace("'", "''") + "'\n")


def inventory(source):
    offline(source)
    return [path.relative_to(source) for name in FOLDERS if name != 'Logs' for path in files(source / name)]

def migrate(source, marker, version, state, scratch, port):
    marker_hash = fingerprint(marker)
    step('available space, offline database and source files')
    members = inventory(source)
    size = sum((source / name).stat().st_size * (1 if name.parts[0] in ('Backups', 'Recovery') else 6)
               for name in members)
    check(shutil.disk_usage(state).free > size + 512 * 1024**2)
    snapshot = scratch / 'snapshot'
    for name in FOLDERS:
        (snapshot / name).mkdir(parents=True)
        (state / name).mkdir()
    step('private snapshot and backup history')
    before = {}
    for name in members:
        section = name.parts[0]
        if section == 'Backups':
            target = state / 'Backups/history' / name.relative_to('Backups')
        elif section == 'Recovery':
            target = state / name
        else:
            target = snapshot / name
        before[name] = copy_checked(source / name, target)
        if section == 'Attachments' or name in (
                Path('Configuration/mail-settings.json'), Path('Configuration/portal-logo.png')):
            check(copy_checked(target, state / name) == before[name])
    # PostgreSQL requires empty directories as well as data files.
    for base, folders, _ in os.walk(source / 'Database'):
        for folder in folders:
            original = regular(Path(base) / folder, True)
            (snapshot / original.relative_to(source)).mkdir(parents=True, exist_ok=True)
    check(not any((snapshot / 'Database/pg_tblspc').iterdir()))
    offline(source)
    step('database configuration and backup keys')
    extra = {}
    env, mail = settings(snapshot, source, marker, extra)
    public = read(state / 'Recovery/backup-recipient.txt').strip()
    private = [line for line in read(state / 'Recovery/backup-identity.txt').splitlines()
               if line and not line.startswith('#')]
    check(re.fullmatch('age1[a-z0-9]{58}', public))
    check(len(private) == 1 and re.fullmatch('AGE-SECRET-KEY-1[A-Z0-9]{58}', private[0]))
    step('encrypted backup and independent database restore')
    from import_database import import_db
    result = import_db(snapshot, state, env, port)
    # A copy needs its own trusted release source. Preserve an explicit opt-out.
    if env.get('PORTAL_UPDATE_AUTOMATIC') == '0':
        result['PORTAL_UPDATE_AUTOMATIC'] = '0'
    check(result['DJANGO_SECRET_KEY'] == env['DJANGO_SECRET_KEY'] and result['PORTAL_MAIL_PAUSED'] == '1')
    check('PORTAL_FIRST_ADMIN_SHA256' not in result and result['PGPASSWORD'] != env['PGPASSWORD'])
    config = state / 'Configuration'
    write_env(config / 'dev-env.ps1', result)
    if mail:
        write_env(config / 'mail-env.ps1', mail)
    p.create_text(config / 'web-port.txt', str(port))
    stored, recovered_mail = settings(state)
    check(stored == {**result, **mail})
    check(mail.items() <= recovered_mail.items())
    step('unchanged original files and recovery history')
    check(marker_hash == fingerprint(marker))
    check(all(fingerprint(path) == digest for path, digest in extra.items()))
    check(set(inventory(source)) == set(before))
    for name, original in before.items():
        check(fingerprint(source / name) == original)
    offline(source)
    report = state / 'import-check.json'
    data = json.loads(read(report))
    data.update(source_version=version, source_files_verified=len(before), mail_paused=True,
                original_backups_preserved=sum(name.parts[0] == 'Backups' for name in before))
    report.write_text(json.dumps(data, indent=2) + '\n', encoding='ascii')


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--source', type=Path, required=True)
    args.add_argument('--state', type=Path, required=True)
    args.add_argument('--port', type=int, required=True)
    args.add_argument('--trial', action='store_true')
    opt = args.parse_args()
    check(sys.platform == 'win32' and sys.flags.isolated and sys.dont_write_bytecode)
    check(Path(sys.executable) == p.PYTHON and Path.cwd() == p.APP)
    check(1024 <= opt.port <= 65535)
    state = canonical(opt.state)
    check(re.fullmatch('TSS-New-[0-9a-f]{32}', state.name) and not any(state.iterdir()))
    check(not state.is_relative_to(p.ROOT) and not p.ROOT.is_relative_to(state))
    source, marker, version = locate(opt.source, state, opt.trial)
    scratch = Path(tempfile.mkdtemp(prefix='import-', dir=state))
    keep = {k:os.environ[k] for k in ('SystemRoot','WINDIR','SystemDrive','COMSPEC','PATHEXT',
                                      'NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE') if k in os.environ}
    os.environ.clear()
    os.environ.update(keep)
    for key in ('APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'HOME', 'TMP', 'TEMP'):
        os.environ[key] = str(scratch)
    os.environ.update(PATH=str(Path(keep['SystemRoot']) / 'System32'), PYTHONDONTWRITEBYTECODE='1',
                      PORTAL_MAIL_PAUSED='1', PORTAL_MAIL_ENABLED='0')
    tempfile.tempdir = str(scratch)
    try:
        migrate(source, marker, version, state, scratch, opt.port)
    finally:
        check(canonical(scratch).parent == state and scratch.name.startswith('import-'))
        check(not (scratch / 'snapshot/Database/postmaster.pid').exists())
        shutil.rmtree(scratch)
    print('Imported portal verified. Mail is paused.', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Tool diagnostics can contain credentials. Keep only the step, module and line.
        tb = error.__traceback__
        while tb.tb_next:
            tb = tb.tb_next
        site = Path(tb.tb_frame.f_code.co_filename).name
        sys.exit(f'Setup failed while {STEP} ({type(error).__name__}, {site}, line {tb.tb_lineno}).')
