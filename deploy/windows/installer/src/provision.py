"""Provision only a new, empty, private data directory created by the Windows setup wizard."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).absolute().parents[1]
APP = ROOT / 'Application'
RUNTIME = ROOT / 'Runtime'
PYTHON = RUNTIME / 'Python/python.exe'
PG = RUNTIME / 'PostgreSQL/bin'
AGE = RUNTIME / 'Tools/age/age.exe'
KEYGEN = AGE.with_name('portal-keygen.exe')
HOST = '127.0.0.1'
STAGE = 'checking installation paths'


def require(value):
    if not value:
        raise ValueError('Provisioning precondition failed')


def regular_path(path):
    require(path.is_absolute() and len(path.drive) == 2 and path.resolve(strict=True) == path)
    for part in (path, *path.parents):
        require(not part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def create_text(path, text):
    with path.open('x', encoding='ascii') as stream:
        stream.write(text + '\n')


def step(label):
    global STAGE
    STAGE = label
    print(label[:1].upper() + label[1:], flush=True)


def run(*args, timeout=120):
    # Never relay tool output or exceptions. A diagnostic could contain a credential.
    subprocess.run(args, cwd=APP, check=True, timeout=timeout, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def choose_port(web):
    with socket.socket() as http, socket.socket() as postgres:
        for sock, port in ((http, web), (postgres, 0)):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((HOST, port))
        return str(postgres.getsockname()[1])


def identify(cluster, port):
    pid = (cluster / 'postmaster.pid').read_text(encoding='utf-8').splitlines()
    require(cluster.resolve() == cluster and Path(pid[1]) == cluster and pid[3] == port)


def create_database(cluster, port, bootstrap, password):
    import psycopg
    from psycopg import sql

    identify(cluster, port)
    with psycopg.connect(host=HOST, port=port, user='portal_bootstrap', password=bootstrap,
                         dbname='postgres', connect_timeout=5, autocommit=True) as conn:
        data_dir, addr, bound = conn.execute(
            "SELECT current_setting('data_directory'), host(inet_server_addr()), inet_server_port()"
        ).fetchone()
        require(Path(data_dir) == cluster and addr == HOST and bound == int(port))
        # Generate the SCRAM verifier in libpq. No password literal goes into SQL or server logs.
        verifier = conn.pgconn.encrypt_password(password.encode(), b'support_portal', b'scram-sha-256')
        conn.execute(sql.SQL('CREATE ROLE support_portal LOGIN NOSUPERUSER NOCREATEROLE CREATEDB PASSWORD {}')
                     .format(sql.Literal(verifier.decode('ascii'))))
        conn.execute('CREATE DATABASE support_portal OWNER support_portal TEMPLATE template0')
        conn.execute('ALTER ROLE portal_bootstrap NOLOGIN PASSWORD NULL')


def check_install(state, temp):
    import django
    django.setup()
    from django.db import connection, connections
    from django.test import Client
    from scripts import recovery, weekly_backup

    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(), current_user, rolsuper, rolcreatedb, rolcreaterole '
                           'FROM pg_roles WHERE rolname = current_user')
            require(cursor.fetchone() == ('support_portal', 'support_portal', False, True, False))
        response = Client(HTTP_HOST='localhost').get('/accounts/first-admin/')
        require(response.status_code == 200 and b'setup_code' in response.content)
    finally:
        connections.close_all()

    step('creating and verifying the encrypted baseline backup')
    cfg = weekly_backup.configuration(APP, RUNTIME)
    require(weekly_backup.backup_directory(APP).parent == state / 'Backups/weekly')
    # Keep the pre-account baseline out of the rolling backup schedule.
    archive = state / 'Backups/initial.age'
    run(PYTHON, '-B', APP / 'scripts/recovery.py', '--age', cfg.age, '--pg-bin', cfg.pg_bin, 'backup',
        '--files', cfg.files, '--output', archive, '--recipients', cfg.recipients, '--quiesced')
    run(AGE, '-d', '-i', state / 'Recovery/backup-identity.txt', '-o', temp / 'backup.tar', archive)
    _, manifest = recovery.unpack_backup(temp)
    require(manifest['tables'] == recovery.database_state('support_portal'))
    require(manifest['tables']['accounts_user']['count'] == 0)


def initialize(state, web, port, temp):
    # Exclude inherited libpq, mail, proxy, Python and Django configuration.
    env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'SystemDrive', 'COMSPEC', 'PATHEXT',
                                      'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE') if k in os.environ}
    os.environ.clear()
    os.environ.update(env)
    for name in ('APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'HOME', 'TEMP', 'TMP'):
        os.environ[name] = str(temp)
    os.environ.update(PATH=str(Path(env['SystemRoot']) / 'System32'), PYTHONDONTWRITEBYTECODE='1',
                      PGCONNECT_TIMEOUT='5', PGOPTIONS='-c statement_timeout=120000',
                      PORTAL_MAIL_PAUSED='1', PORTAL_MAIL_ENABLED='0')
    tempfile.tempdir = str(temp)
    identity = state / 'Recovery/backup-identity.txt'
    recipient = state / 'Recovery/backup-recipient.txt'
    step('generating new backup keys')
    run(KEYGEN, identity, recipient, timeout=30)
    keys = [line for line in identity.read_bytes().splitlines() if line and not line.startswith(b'#')]
    require(len(keys) == 1 and re.fullmatch(rb'AGE-SECRET-KEY-1[A-Z0-9]{58}', keys[0]))
    require(re.fullmatch(rb'age1[a-z0-9]{58}', recipient.read_bytes().strip()))

    cluster = state / 'Database'
    config = state / 'Configuration'
    setup = secrets.token_urlsafe(24)
    settings = dict(PGHOST=HOST, PGHOSTADDR=HOST, PGPORT=port, PGDATABASE='support_portal', PGUSER='support_portal',
                    PGPASSWORD=secrets.token_urlsafe(36), DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
                    DJANGO_SETTINGS_MODULE='config.pilot', DJANGO_DEBUG='0', DJANGO_ALLOWED_HOSTS='localhost,127.0.0.1',
                    PORTAL_BASE_URL=f'http://{HOST}:{web}', PORTAL_FIRST_ADMIN_SHA256=hashlib.sha256(setup.encode()).hexdigest())
    step('initializing the dedicated PostgreSQL database')
    bootstrap = secrets.token_urlsafe(36)
    pwfile = temp / 'init.pw'
    create_text(pwfile, bootstrap)
    try:
        run(PG / 'initdb.exe', '-D', cluster, '--encoding=UTF8', '--locale=C', '--auth=scram-sha-256',
            '-U', 'portal_bootstrap', '--pwfile', pwfile, timeout=180)
    finally:
        pwfile.unlink(missing_ok=True)
    ctl = [PG / 'pg_ctl.exe', '-D', cluster, '-w', '-t', '45']
    try:
        run(*ctl, '-l', state / 'Logs/postgres.log', '-o', f'-h {HOST} -p {port}', 'start', timeout=60)
        step('creating the application database and restricted login')
        create_database(cluster, port, bootstrap, settings['PGPASSWORD'])
        os.environ.update(settings, PORTAL_NATIVE_STATE_DIR=str(state), PRIVATE_ATTACHMENT_ROOT=str(state / 'Attachments'),
                          PORTAL_RUNTIME=str(RUNTIME), PORTAL_PG_BIN=str(PG), PORTAL_BACKUP_AGE=str(AGE),
                          PORTAL_BACKUP_RECIPIENTS=str(recipient))
        step('applying and checking database migrations')
        run(PYTHON, '-B', 'manage.py', 'migrate', '--noinput', '--verbosity', '0', timeout=180)
        run(PYTHON, '-B', 'manage.py', 'migrate', '--check', '--noinput')
        run(PYTHON, '-B', 'manage.py', 'check')
        step('checking the first administrator page')
        check_install(state, temp)
    finally:
        if (cluster / 'postmaster.pid').exists():
            identify(cluster, port)
            run(*ctl, '-m', 'fast', 'stop', timeout=60)
        require(not (cluster / 'postmaster.pid').exists())

    step('saving private configuration')
    # All values are generated locally. Single-quote literals keep PowerShell expansion disabled.
    require(all(not any(ch in v for ch in "'\r\n") for v in settings.values()))
    create_text(config / 'dev-env.ps1', '\n'.join(f"$env:{k} = '{v}'" for k, v in settings.items()))
    create_text(config / 'web-port.txt', str(web))
    create_text(config / 'first-admin.txt', setup)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--port', required=True, type=int)
    args = parser.parse_args()
    state = args.state
    require(sys.platform == 'win32' and sys.flags.isolated and sys.dont_write_bytecode)
    require(Path(sys.executable) == PYTHON and Path.cwd() == APP and Path(__file__).parent == ROOT / 'Launchers')
    for path in (APP, PYTHON, PG, AGE, KEYGEN, Path(__file__), state):
        regular_path(path)
    require(not state.is_relative_to(ROOT) and not ROOT.is_relative_to(state))
    require(not os.path.lexists(APP / '.local/state-dir.txt') and not any(state.iterdir()))
    require(1 <= args.port <= 65535)
    step('checking available local ports')
    port = choose_port(args.port)
    for name in ('Database', 'Attachments', 'Configuration', 'Recovery', 'Logs', 'Backups'):
        (state / name).mkdir()
    with tempfile.TemporaryDirectory(dir=state, prefix='provision-') as temp:
        initialize(state, args.port, port, Path(temp))
    print('Fresh portal data verified. PostgreSQL is stopped.', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.exit(f'Setup failed while {STAGE} ({type(error).__name__}). No existing installation was changed.')

