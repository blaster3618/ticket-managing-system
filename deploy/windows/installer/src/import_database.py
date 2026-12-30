"""Restore only portal records from a private, offline PostgreSQL snapshot."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

import psycopg
from psycopg import sql

from provision import (AGE, APP, HOST, PG, PYTHON, RUNTIME, choose_port, create_database,
                       create_text, identify, regular_path, require, run, step)
from scripts import recovery, weekly_backup
from scripts.restore_data import restore_tables


def sanitize(cluster):
    regular_path(cluster)
    require((cluster / 'PG_VERSION').read_text().strip() == '17')
    for name in ('postmaster.pid', 'recovery.signal', 'standby.signal', 'backup_label',
                 'tablespace_map', 'recovery.conf'):
        require(not os.path.lexists(cluster / name))
    require(not any((cluster / 'pg_tblspc').iterdir()))
    # The caller has checked every copied entry for links. Never load source paths or hooks.
    for name, text in {
        'postgresql.conf': "listen_addresses = '127.0.0.1'\nautovacuum = off\nmax_logical_replication_workers = 0",
        'postgresql.auto.conf': '',
        'pg_hba.conf': 'host all all 127.0.0.1/32 md5',
        'pg_ident.conf': '',
    }.items():
        path = cluster / name
        if os.path.lexists(path):
            regular_path(path)
            require(path.is_file() and path.stat().st_nlink == 1)
            path.unlink()
        create_text(path, text)
    info = subprocess.check_output([PG / 'pg_controldata.exe', cluster], cwd=APP, timeout=30,
                                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    require(re.search(rb'(?m)^Database cluster state:[ \t]+shut down\r?$', info))


@contextmanager
def running(root, port):
    cluster = root / 'Database'
    ctl = [PG / 'pg_ctl.exe', '-D', cluster, '-w', '-t', '60']
    pid = cluster / 'postmaster.pid'
    require(not os.path.lexists(pid))
    try:
        run(*ctl, '-l', root / 'Logs/postgres.log', '-o', f'-h {HOST} -p {port}', 'start', timeout=75)
        identify(cluster, port)
        yield
    finally:
        if pid.exists():
            identify(cluster, port)
            run(*ctl, '-m', 'fast', 'stop', timeout=75)
        require(not pid.exists())


def next_values(session):
    result = {}
    for name, increment in session.execute(
            "SELECT sequencename, increment_by FROM pg_catalog.pg_sequences WHERE schemaname='public'").fetchall():
        value, called = session.execute(sql.SQL('SELECT last_value, is_called FROM {}').format(
            sql.Identifier('public', name))).fetchone()
        result[name] = value + increment if called else value
    return result


def check_server(session, root, port):
    identify(root / 'Database', port)
    started = int((root / 'Database/postmaster.pid').read_text(encoding='utf-8').splitlines()[2])
    user, db, host, bound, timestamp = session.execute(
        "SELECT current_user, current_database(), host(inet_server_addr()), inet_server_port(), "
        "extract(epoch FROM pg_postmaster_start_time())").fetchone()
    require((user, db, host, bound) == (os.environ['PGUSER'], os.environ['PGDATABASE'], HOST, int(port)))
    require(abs(timestamp - started) < 2)


def save_snapshot(snapshot, state, source_env, port, archive, temp):
    db = source_env['PGDATABASE']
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,62}', db))
    require(source_env['PGUSER'] and source_env['PGPASSWORD'] and source_env['DJANGO_SECRET_KEY'])
    os.environ.update(PGHOST=HOST, PGHOSTADDR=HOST, PGPORT=port, PGDATABASE=db,
                      PGUSER=source_env['PGUSER'], PGPASSWORD=source_env['PGPASSWORD'],
                      PGOPTIONS='-c search_path=pg_catalog,public -c default_transaction_read_only=on')
    with running(snapshot, port), psycopg.connect(connect_timeout=5) as conn:
        check_server(conn, snapshot, port)
        provider, collate, ctype, encoding = conn.execute(
            "SELECT datlocprovider::text, datcollate, datctype, pg_encoding_to_char(encoding) "
            "FROM pg_catalog.pg_database WHERE datname=current_database()").fetchone()
        require(provider == 'c' and encoding == 'UTF8')
        counters = next_values(conn)
        step('creating and decrypting the encrypted pre-import backup')
        run(PYTHON, '-B', APP / 'scripts/recovery.py', '--age', AGE, '--pg-bin', PG, 'backup',
            '--files', snapshot / 'Attachments', '--output', archive,
            '--recipients', state / 'Recovery/backup-recipient.txt', '--quiesced',
            '--mail-settings', snapshot / 'Configuration/mail-settings.json', timeout=3600)
        run(AGE, '-d', '-i', state / 'Recovery/backup-identity.txt', '-o', temp / 'backup.tar',
            archive, timeout=1800)
        data, manifest = recovery.unpack_backup(temp)
        require(manifest['database'] == db and manifest['tables'] == recovery.database_state(db))
        require(next_values(conn) == counters)
        expected = {key: value for key, value in manifest['files'].items() if key != 'database.dump'}
        actual = {'attachments/' + file.name: recovery.digest(file) for file in (state / 'Attachments').iterdir()}
        mail = state / 'Configuration/mail-settings.json'
        if mail.exists():
            actual['mail-settings.json'] = recovery.digest(mail)
        require(actual == expected)
    return data / 'database.dump', manifest['tables'], counters, collate, ctype


def load_records(state, settings, dump, tables, counters):
    import django
    django.setup()
    from django.db import connection, connections, transaction
    from accounts.models import User
    from mail_integration.configuration import read_configuration, settings as mail

    try:
        require(not read_configuration()[1] and not mail.PORTAL_MAIL_ENABLED)
        require(weekly_backup.configuration(APP, RUNTIME).files == state / 'Attachments')
        require(weekly_backup.backup_directory(APP).parent == state / 'Backups/weekly')
        with transaction.atomic():
            check_server(connection.connection, state, settings['PGPORT'])
            require(set(tables) == {*connection.introspection.django_table_names(), 'django_migrations'})
            restore_tables(connection, PG, dump, set(tables))
            require(recovery.database_state(settings['PGDATABASE'], session=connection.connection) == tables)
            require(next_values(connection.connection) == counters)
            recovery.checked_attachments(state / 'Attachments', settings['PGDATABASE'], session=connection.connection)
            admins = User.objects.filter(is_active=True, is_superuser=True).only('password')
            usable = sum(admin.has_usable_password() for admin in admins)
            require(usable > 0)
        return usable
    finally:
        connections.close_all()


def import_db(snapshot: Path, state: Path, source_env: dict, web: int) -> dict:
    """Only the private snapshot is opened by PostgreSQL. It is never the live portal."""
    for folder in (state, snapshot, state / 'Database', state / 'Backups', state / 'Recovery',
                   state / 'Logs', state / 'Attachments', snapshot / 'Logs'):
        regular_path(folder)
    require(snapshot.parent != state and snapshot.is_relative_to(state))
    require(snapshot.relative_to(state).parts[0].lower() not in
            {'database', 'configuration', 'logs', 'attachments', 'recovery', 'backups'})
    require(not any((state / 'Database').iterdir()))
    archive = state / 'Backups/pre-import.age'
    require(not os.path.lexists(archive) and not os.path.lexists(state / 'import-check.json'))
    for name in list(os.environ):
        if name.startswith('PG') or name == 'PORTAL_FIRST_ADMIN_SHA256':
            del os.environ[name]
    os.environ.update(LC_ALL='C', PGCONNECT_TIMEOUT='5', PORTAL_MAIL_PAUSED='1', PORTAL_MAIL_ENABLED='0')
    step('checking the offline database snapshot')
    sanitize(snapshot / 'Database')
    old_port = str(int(source_env['PGPORT']))
    require(web != int(old_port))
    port = next(p for p in (choose_port(web) for _ in range(10)) if p != old_port)
    with tempfile.TemporaryDirectory(dir=state, prefix='db-import-') as scratch:
        temp = Path(scratch)
        dump, tables, counters, collate, ctype = save_snapshot(snapshot, state, source_env, port, archive, temp)
        step('initializing an independent PostgreSQL cluster')
        os.environ.pop('PGOPTIONS')
        new_port = next(p for p in (choose_port(web) for _ in range(10)) if p not in {old_port, port})
        settings = dict(PGHOST=HOST, PGHOSTADDR=HOST, PGPORT=new_port, PGDATABASE='support_portal',
                        PGUSER='support_portal', PGPASSWORD=secrets.token_urlsafe(36),
                        DJANGO_SECRET_KEY=source_env['DJANGO_SECRET_KEY'], DJANGO_DEBUG='0',
                        DJANGO_SETTINGS_MODULE='config.pilot', DJANGO_ALLOWED_HOSTS='localhost,127.0.0.1',
                        PORTAL_BASE_URL=f'http://{HOST}:{web}', PORTAL_MAIL_PAUSED='1')
        os.environ.update(settings, PORTAL_NATIVE_STATE_DIR=str(state), PRIVATE_ATTACHMENT_ROOT=str(state / 'Attachments'),
                          PORTAL_RUNTIME=str(RUNTIME), PORTAL_PG_BIN=str(PG), PORTAL_BACKUP_AGE=str(AGE),
                          PORTAL_BACKUP_RECIPIENTS=str(state / 'Recovery/backup-recipient.txt'))
        bootstrap = secrets.token_urlsafe(36)
        pwfile = temp / 'bootstrap.pw'
        create_text(pwfile, bootstrap)
        try:
            run(PG / 'initdb.exe', '-D', state / 'Database', '--encoding=UTF8', '--locale=C',
                '--lc-collate=' + collate, '--lc-ctype=' + ctype, '--auth=scram-sha-256',
                '-U', 'portal_bootstrap', '--pwfile', pwfile, timeout=180)
        finally:
            pwfile.unlink(missing_ok=True)
        with running(state, new_port):
            create_database(state / 'Database', new_port, bootstrap, settings['PGPASSWORD'])
            step('applying database migrations and restoring portal records')
            run(PYTHON, '-B', 'manage.py', 'migrate', '--noinput', '--verbosity', '0', timeout=360)
            admins = load_records(state, settings, dump, tables, counters)
            step('checking restored data, attachments and administrator access')
            run(PYTHON, '-B', 'manage.py', 'migrate', '--check', '--noinput')
            run(PYTHON, '-B', 'manage.py', 'check')
            require(recovery.database_state(settings['PGDATABASE']) == tables)
    counts = dict(tables=len(tables), rows=sum(t['count'] for t in tables.values()),
                  accounts=tables['accounts_user']['count'], tickets=tables['tickets_ticket']['count'],
                  messages=tables['tickets_message']['count'], companies=tables['accounts_company']['count'],
                  attachments=len(list((state / 'Attachments').iterdir())), sequences=len(counters),
                  active_admins=admins, backup_sha256=recovery.digest(archive))
    create_text(state / 'import-check.json', json.dumps(counts, indent=2))
    return settings
