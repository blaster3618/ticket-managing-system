"""Check a stopped portal on a private copy, before and after the application switch."""
import argparse
import ctypes
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).absolute().parent))
import provision as p
import import_portal as native
from provision import require

failure = 31


def private_state(state):
    require(sys.platform == 'win32' and sys.flags.isolated and sys.dont_write_bytecode)
    require(Path.cwd() == p.APP and Path(sys.executable) == p.PYTHON)
    require(not ctypes.windll.shell32.IsUserAnAdmin())
    for path in (state, p.ROOT, p.APP, p.PYTHON, p.PG, p.AGE, Path(__file__)):
        native.canonical(path)
    require(not state.is_relative_to(p.ROOT) and not p.ROOT.is_relative_to(state))
    for name in native.FOLDERS:
        native.regular(state / name, True)
    destination = state / 'Backups/maintenance'
    if os.path.lexists(destination):
        native.regular(destination, True)
    # Only the installing Windows user, administrators and SYSTEM may access the snapshot or archives.
    os.environ['TSS_STATE'] = str(state)
    p.run(Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe',
          '-NoProfile', '-NonInteractive', '-Command', r"""
$ErrorActionPreference='Stop'
$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
foreach($dir in @($env:TSS_STATE,($env:TSS_STATE+'\Backups'),($env:TSS_STATE+'\Backups\maintenance'))){
    if(![IO.Directory]::Exists($dir)){continue}
    $acl=[IO.Directory]::GetAccessControl($dir)
    if ($dir -eq $env:TSS_STATE -and !$acl.AreAccessRulesProtected){exit 1}
    $rules=$acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
    if (!$rules.Count -or $rules.IdentityReference.Value -notcontains $sid){exit 1}
    foreach($entry in $rules){
        if ($entry.IdentityReference.Value -notin @($sid,'S-1-5-18','S-1-5-32-544')){exit 1}
    }
}
""", timeout=30)
    return destination


def retained_installation(state, destination, startup):
    product = p.ROOT.name if startup else p.ROOT.name.removesuffix(' - Maintenance')
    names = ('Ticket Support System', 'Ticket Support System - Imported')
    require(product in names and p.ROOT.name == product + ('' if startup else ' - Maintenance'))
    # A relocated folder may have a new name, but the other installation's name stays reserved.
    require(all(state.name.casefold() != name.casefold() or name == product for name in names))
    # Manual portals can share this directory layout. Require a prior uninstall archive.
    for archive in destination.glob('uninstall-*.age'):
        if re.fullmatch(r'uninstall-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{16}\.age', archive.name):
            with native.regular(archive).open('rb') as stream:
                if stream.readline(64) == b'age-encryption.org/v1\n':
                    return
    raise ValueError('No retained installation')


def last_backup(state):
    """Use archive dates rather than modification times changed by copying a data folder."""
    dates = []
    for archive in native.files(state / 'Backups'):
        relative = archive.relative_to(state / 'Backups').as_posix()
        maintenance = re.fullmatch(
            r'maintenance/(?:upgrade|repair|uninstall|reconnect|modify)-(\d{8}T\d{6}Z)-[0-9a-f]{16}\.age', relative)
        weekly = re.fullmatch(r'weekly/[0-9a-f]{16}/weekly-(\d{4}-\d\d-\d\d_\d{12}Z)\.age', relative)
        if not (maintenance or weekly):
            continue
        with archive.open('rb') as stream:
            if stream.readline(64) != b'age-encryption.org/v1\n':
                continue
        try:
            if maintenance:
                dates.append(datetime.strptime(maintenance[1], '%Y%m%dT%H%M%SZ'))
            elif archive.with_suffix('.json').is_file():
                dates.append(datetime.strptime(weekly[1], '%Y-%m-%d_%H%M%S%fZ'))
        except ValueError:
            continue
    require(dates)  # A retained installation must have a dated uninstall backup.
    return max(dates).strftime('%Y-%m-%d %H:%M UTC')


def confirm_reconnection(state, tables):
    # save_snapshot already checked these counts against the offline database copy.
    # Entity is a company in the UI. Company is a group.
    message = (f"Database location\n{state / 'Database'}\n\n"
               f"Companies    {tables['accounts_entity']['count']:,}\n"
               f"Tickets         {tables['tickets_ticket']['count']:,}\n"
               f"Last backup   {last_backup(state)}\n\n"
               "Reinstall the portal using this data?")
    # Yes / No, default No. This runs only for an interactive, pre-switch verification.
    if ctypes.windll.user32.MessageBoxW(None, message, 'Review existing portal data', 0x10000 | 0x124) != 6:
        raise SystemExit(57)


def inventory(state):
    native.offline(state)
    paths = {path.relative_to(state) for name in ('Database', 'Attachments', 'Configuration')
             for path in native.files(state / name)}
    for name in ('backup-recipient.txt', 'backup-identity.txt'):
        paths.add(native.regular(state / 'Recovery' / name).relative_to(state))
    return paths


def snapshot_copy(state, clone):
    global failure
    failure = 32
    paths = inventory(state)
    failure = 33
    size = sum((state / name).stat().st_size for name in paths)
    require(shutil.disk_usage(state).free > 6 * size + 512 * 1024**2)
    for name in native.FOLDERS:
        (clone / name).mkdir(parents=True)
    original = {}
    for name in paths:
        require(not os.path.lexists(state / 'Database/postmaster.pid'))
        original[name] = native.copy_checked(state / name, clone / name)
    # Empty PostgreSQL directories are required, including pg_tblspc.
    for base, folders, _ in os.walk(state / 'Database'):
        for folder in folders:
            child = native.regular(Path(base) / folder, True)
            (clone / child.relative_to(state)).mkdir(parents=True, exist_ok=True)
    failure = 32
    native.offline(state)
    return original


def port_for_clone(old, web):
    # Only bind ephemeral loopback ports, never probe the installed portal or database.
    return next(port for port in (p.choose_port(0) for _ in range(12)) if port not in (old, web))


def launch(web, inject_failure):
    """Run the installed web command without starting the background job supervisor."""
    global failure
    from scripts.local_runtime import web_command
    p.choose_port(int(web))  # Exclusive bind only. Never send a request to an existing listener.
    with socket.socket() as conflict:
        if inject_failure:
            conflict.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            conflict.bind((p.HOST, int(web)))
        server = subprocess.Popen(web_command(int(web)), cwd=p.APP, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            if inject_failure:
                require(server.wait(timeout=45) != 0)
                failure = 55  # Only the isolated trial can intentionally block the Waitress bind.
                raise ValueError('Trial startup failed as expected')
            powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
            p.run(powershell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'RemoteSigned',
                  '-File', p.ROOT / 'Launchers/open.ps1', '-VerifyPid', str(server.pid), timeout=75)
            require(server.poll() is None)
        finally:
            if server.poll() is None:
                server.terminate()
            server.wait(timeout=15)


def health(clone, db, settings, tables, web=None, inject_failure=False):
    import django
    from django.db import connection, connections
    from django.test import Client
    from mail_integration.configuration import read_configuration, settings as mail

    os.environ.update(DJANGO_SETTINGS_MODULE='config.pilot', DJANGO_SECRET_KEY=settings['DJANGO_SECRET_KEY'],
                      DJANGO_ALLOWED_HOSTS='localhost,127.0.0.1', PORTAL_NATIVE_STATE_DIR=str(clone),
                      PRIVATE_ATTACHMENT_ROOT=str(clone / 'Attachments'), PORTAL_RUNTIME=str(p.RUNTIME),
                      PORTAL_PG_BIN=str(p.PG), PORTAL_BACKUP_AGE=str(p.AGE),
                      PORTAL_BACKUP_RECIPIENTS=str(clone / 'Recovery/backup-recipient.txt'),
                      PGOPTIONS='-c default_transaction_read_only=on')
    django.setup()
    with db.running(clone, os.environ['PGPORT']):
        try:
            connection.ensure_connection()
            db.check_server(connection.connection, clone, os.environ['PGPORT'])
            require(not read_configuration()[1] and not mail.PORTAL_MAIL_ENABLED)
            if tables is not None:
                require(set(tables) == {*connection.introspection.django_table_names(), 'django_migrations'})
            p.run(p.PYTHON, '-B', 'manage.py', 'migrate', '--check', '--noinput', timeout=180)
            p.run(p.PYTHON, '-B', 'manage.py', 'check')
            response = Client(HTTP_HOST='localhost').get('/accounts/login/')
            require(response.status_code == 200 and b'name="ticket-portal"' in response.content)
            if web is not None:
                launch(web, inject_failure)
        finally:
            connections.close_all()


def verify(state, scratch, archive, startup, inject_failure, confirm_data=False):
    global failure
    clone = scratch / 'snapshot'
    before = snapshot_copy(state, clone)
    failure = 34
    settings, mail = native.settings(clone, original=state)
    if not startup:
        os.environ.update(mail)
    recipient = native.read(clone / 'Recovery/backup-recipient.txt').strip()
    keys = [line for line in native.read(clone / 'Recovery/backup-identity.txt').splitlines()
            if line and not line.startswith('#')]
    require(re.fullmatch('age1[a-z0-9]{58}', recipient))
    require(len(keys) == 1 and re.fullmatch('AGE-SECRET-KEY-1[A-Z0-9]{58}', keys[0]))
    web = native.read(clone / 'Configuration/web-port.txt').strip()
    require(1024 <= int(web) <= 65535 and int(web) != int(settings['PGPORT']))
    import import_database as db
    failure = 32
    db.sanitize(clone / 'Database')
    native.offline(state)
    if startup:
        failure = 54
        marker = native.canonical(p.APP / '.local/state-dir.txt')
        require(native.read(marker).splitlines() == [str(state)])
        # Exercise the configured web port, but never let the real launcher use the source database.
        p.choose_port(int(settings['PGPORT']))
        os.environ.update(PGHOST=p.HOST, PGHOSTADDR=p.HOST, PGUSER=settings['PGUSER'],
                          PGDATABASE=settings['PGDATABASE'], PGPASSWORD=settings['PGPASSWORD'],
                          PORTAL_BASE_URL=f'http://{p.HOST}:{web}', DJANGO_DEBUG='0',
                          PSModuleAnalysisCachePath=str(scratch / 'ModuleAnalysisCache'))
        tables = digest = None
    else:
        failure = 35
        port = port_for_clone(settings['PGPORT'], web)
        _, tables, _, _, _ = db.save_snapshot(clone, clone, settings, port, archive, scratch)
        digest = native.fingerprint(archive)
        failure = 36
    os.environ['PGPORT'] = port_for_clone(settings['PGPORT'], web)
    health(clone, db, settings, tables, web if startup else None, inject_failure)
    if confirm_data:
        confirm_reconnection(state, tables)
    failure = 32
    require(inventory(state) == before.keys())
    for name, expected in before.items():
        require(native.fingerprint(state / name) == expected)
    native.offline(state)
    return digest


def main():
    global failure
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--action', choices=('upgrade', 'repair', 'uninstall', 'reconnect', 'modify'), required=True)
    parser.add_argument('--startup', action='store_true')
    parser.add_argument('--confirm-data', action='store_true')
    parser.add_argument('--test-startup-failure', action='store_true')
    opt = parser.parse_args()
    state = opt.state
    require(not opt.startup or opt.action != 'uninstall')
    require(not opt.confirm_data or (opt.action == 'reconnect' and not opt.startup))
    if opt.test_startup_failure:
        trial = p.ROOT.parent.parent
        require(opt.startup and re.fullmatch(r'TSS-Trial-[a-f0-9]{12}', trial.name))
        require(p.ROOT.parent == trial / 'Program Files' and state == trial / 'ProgramData' / p.ROOT.name)
    keep = {k: os.environ[k] for k in ('SystemRoot','WINDIR','SystemDrive','COMSPEC','PATHEXT',
                                       'NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE') if k in os.environ}
    os.environ.clear()
    os.environ.update(keep)
    os.environ.update(PATH=str(Path(keep['SystemRoot']) / 'System32'), LC_ALL='C', PGCONNECT_TIMEOUT='5',
                      PYTHONDONTWRITEBYTECODE='1', PORTAL_MAIL_PAUSED='1', PORTAL_MAIL_ENABLED='0')
    destination = private_state(state)
    if opt.action == 'reconnect':
        retained_installation(state, destination, opt.startup)
    failure = 32
    native.offline(state)
    failure = 33
    scratch = Path(tempfile.mkdtemp(prefix='maintenance-', dir=state))
    name = opt.action + '-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + secrets.token_hex(8)
    pending = state / (name + '.pending')
    staged = False
    try:
        try:
            for key in ('APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'HOME', 'TEMP', 'TMP'):
                os.environ[key] = str(scratch)
            tempfile.tempdir = str(scratch)
            archive = scratch / 'verified.age'
            digest = verify(state, scratch, archive, opt.startup, opt.test_startup_failure, opt.confirm_data)
            if opt.startup:
                return
            failure = 37
            archive.rename(pending)
            staged = True
        finally:
            previous, failure = failure, 37
            require(native.canonical(scratch).parent == state and scratch.name.startswith('maintenance-'))
            require(not os.path.lexists(scratch / 'snapshot/Database/postmaster.pid'))
            shutil.rmtree(scratch)
            failure = previous
        failure = 32
        native.offline(state)
        failure = 37
        destination.mkdir(exist_ok=True)
        native.canonical(destination)
        require(native.fingerprint(pending) == digest)
        # Windows rename fails if a file by this name already exists.
        pending.rename(destination / (name + '.age'))
        staged = False
    finally:
        if staged and os.path.lexists(pending):
            native.regular(pending).unlink()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit(failure)
