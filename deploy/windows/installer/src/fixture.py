"""Synthetic end-to-end checks for isolated Phase 3F maintenance trials."""

import hashlib
import http.client
from http.cookies import SimpleCookie
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess as sp
import time
from urllib.parse import urlencode

from exercise import WORK, HOST, check, checked_path, passed


# Execute inside the trial's embedded interpreter. Supply the generated password via stdin.
ORM = '''
import os, sys, uuid, hashlib, json, django
from pathlib import Path
django.setup()
from django.db import connection, transaction
from accounts.models import Company, Entity, User
from tickets.models import Ticket, Message, Attachment
from mail_integration.configuration import read_configuration, settings
root = Path(os.environ['PORTAL_NATIVE_STATE_DIR'])
with connection.cursor() as cursor:
    cursor.execute('SELECT current_database(), current_user, host(inet_server_addr()),\
 inet_server_port(), extract(epoch FROM pg_postmaster_start_time())')
    db, user, host, port, started = cursor.fetchone()
    assert (db, user, host, port) == ('support_portal', 'support_portal', '127.0.0.1', int(os.environ['PGPORT']))
    assert abs(started - int((root / 'Database/postmaster.pid').read_text().splitlines()[2])) < 2
password = sys.stdin.read()
assert len(password) >= 32
subject = 'Receipt printer loses connection'
reply = 'The network light turns amber when the cable moves.'
content = b'Printer check\\nNetwork link interrupted at 14:05\\n'
mail = {'PORTAL_MAIL_ENABLED': True, 'MAIL_FROM': 'trial@example.invalid',
        'MAIL_SMTP_HOST': 'smtp.example.invalid', 'MAIL_SMTP_PORT': 465,
        'MAIL_IMAP_HOST': 'imap.example.invalid', 'MAIL_IMAP_PORT': 993}
files = root / 'Attachments'
if sys.argv[1] == 'seed':
    assert not User.objects.exists() and not Ticket.objects.exists() and not any(files.iterdir())
    with transaction.atomic():
        admin = User.objects.create_superuser('import_admin', 'admin@example.invalid',\
 password, must_change_password=False)
        group = Company.objects.create(name='Trial Group')
        company = Entity.objects.create(company=group, name='Trial Branch')
        customer = User.objects.create_user('import_customer', 'customer@example.invalid', company=group)
        ticket = Ticket.objects.create(requester=customer, created_by=customer, owner=admin, company=group,
            entity=company, company_name_at_submission=group.name, entity_name_at_submission=company.name,
            requester_name_at_submission=customer.username, subject=subject, requester_priority='normal',
            scenario='Receipts stop printing during checkout.')
        msg = Message.objects.create(ticket=ticket, author=customer, body=reply, visibility='public')
        key = uuid.uuid4().hex
        with (files/key).open('xb') as out:
            out.write(content)
        Attachment.objects.create(ticket=ticket, message=msg, uploader=customer, storage_key=key, size=len(content),
            original_filename='printer-check.txt', content_type='text/plain', scan_status='approved')
    with (root/'Configuration/mail-settings.json').open('x', encoding='utf8') as out:
        json.dump(mail, out)
assert read_configuration() == (mail, '')
assert settings.PORTAL_MAIL_PAUSED and not settings.PORTAL_MAIL_ENABLED
if sys.argv[1] == 'verify':
    assert settings.MAIL_SENT_FOLDER == 'TrialSent'
admin = User.objects.get(username='import_admin', is_superuser=True, is_active=True)
assert admin.check_password(password)
ticket = Ticket.objects.get(subject=subject, owner=admin, requester__username='import_customer')
assert ticket.company.name == 'Trial Group' and ticket.requester.company == ticket.company
assert ticket.entity.name == 'Trial Branch' and ticket.entity.company == ticket.company
msg = ticket.messages.get(author=ticket.requester, visibility='public', body=reply)
file = msg.attachments.get(ticket=ticket, uploader=ticket.requester, scan_status='approved')
assert uuid.UUID(hex=file.storage_key).hex == file.storage_key and file.size == len(content)
assert hashlib.sha256((files/file.storage_key).read_bytes()).digest() == hashlib.sha256(content).digest()
'''


def login(web, port, password):
    cookies = SimpleCookie()

    def request(path, form=None):
        check(web.poll() is None and path.startswith('/') and not path.startswith('//'))
        conn = http.client.HTTPConnection(HOST, port, timeout=15)
        try:
            headers = {'Cookie': '; '.join(f'{k}={v.value}' for k, v in cookies.items())}
            if form:
                headers.update({'Content-Type': 'application/x-www-form-urlencoded', 'Origin': f'http://{HOST}:{port}'})
            conn.request('POST' if form else 'GET', path, urlencode(form) if form else None, headers)
            response = conn.getresponse()
            for cookie in response.headers.get_all('Set-Cookie', []):
                cookies.load(cookie)
            return response.status, response.read(), response.getheader('Location')
        finally:
            conn.close()

    deadline = time.monotonic() + 40
    while True:
        try:
            status, html, _ = request('/accounts/login/')
            break
        except ConnectionRefusedError:
            check(time.monotonic() < deadline)
            time.sleep(0.3)
    check(status == 200 and b'name="ticket-portal"' in html and b'/accounts/first-admin/' not in html)
    token = re.search(rb'name="csrfmiddlewaretoken"\s+value="([a-zA-Z0-9]+)"', html)
    check(token and 'csrftoken' in cookies and request('/accounts/first-admin/')[0] == 404)
    status, _, path = request(
        '/accounts/login/', dict(username='import_admin', password=password, csrfmiddlewaretoken=token[1].decode())
    )
    check(status == 302 and 'sessionid' in cookies)
    for _ in range(5):
        status, html, path = request(path)
        if status == 200:
            break
        check(status in (301, 302))
    check(status == 200 and b'id="portal-shell"' in html)
    passed('Original administrator signed in over loopback HTTP, first administrator setup closed')


TABLES = r'''
import hashlib, json, os
from scripts.recovery import database_state
tables = database_state(os.environ['PGDATABASE'])
assert {'accounts_user', 'tickets_ticket', 'tickets_message', 'tickets_attachment'} <= tables.keys()
print(hashlib.sha256(json.dumps(tables, sort_keys=True).encode()).hexdigest())
'''


def check_trial_tree(root):
    pending = [checked_path(root)]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for item in entries:
                info = item.stat(follow_symlinks=False)
                check(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(item.path)
                else:
                    # Windows DirEntry may omit the link count.
                    check(stat.S_ISREG(info.st_mode) and (info.st_nlink or os.lstat(item.path).st_nlink) == 1)


def trial(root, password, mode, imported=False):
    check(mode in ('seed', 'verify') and WORK.parent.name == 'installer' and root.parent == WORK)
    check(re.fullmatch(r'TSS-Trial-[a-f0-9]{12}', root.name))
    checked_path(root)
    name = 'Ticket Support System' + (' - Imported' if imported else '')
    install, state = root / 'Program Files' / name, root / 'ProgramData' / name
    check_trial_tree(install)
    check_trial_tree(state)
    app, runtime = install / 'Application', install / 'Runtime'
    config, db = state / 'Configuration', state / 'Database'
    pid = db / 'postmaster.pid'
    check(Path((app / '.local/state-dir.txt').read_text(encoding='utf-8-sig').strip()) == state)
    check(not os.path.lexists(pid) and (db / 'PG_VERSION').read_text().strip() == '17')
    baseline = root / ('imported-tables.sha256' if imported else 'fixture-tables.sha256')
    sentinel = state / 'Docker/ignored.txt'
    sentinel_data = b'Docker state must survive native portal maintenance.'
    dev = config / 'dev-env.ps1'
    code = config / 'first-admin.txt'
    settings = {}
    for file in (dev, config / 'mail-env.ps1', config / 'backup-env.ps1'):
        if file.exists():
            for line in file.read_text(encoding='utf-8-sig').splitlines():
                if not line.strip() or line.lstrip().startswith('#'):
                    continue
                match = re.fullmatch(r"\s*\$env:([A-Z0-9_]+)\s*=\s*'((?:[^']|'')*)'\s*", line)
                check(match)
                settings[match[1]] = match[2].replace("''", "'")
    check(settings['PGHOST'] == settings.get('PGHOSTADDR', HOST) == HOST)
    check(settings['PGDATABASE'] == settings['PGUSER'] == 'support_portal')
    check(settings['DJANGO_SETTINGS_MODULE'] == 'config.pilot')
    if mode == 'seed':
        check(hashlib.sha256(code.read_bytes().strip()).hexdigest() == settings['PORTAL_FIRST_ADMIN_SHA256'])
        check((state / 'Backups/initial.age').read_bytes().startswith(b'age-encryption.org/v1'))
    else:
        check(not code.exists() and 'PORTAL_FIRST_ADMIN_SHA256' not in settings)
        check(
            settings['PORTAL_MAIL_PAUSED'] == '1'
            and (not sentinel.exists() if imported else sentinel.read_bytes() == sentinel_data)
        )
        check(checked_path(baseline).is_file() and baseline.stat().st_nlink == 1)
    pgport = int(settings['PGPORT'])
    port = int((config / 'web-port.txt').read_text())
    check(port != pgport)
    for value in (pgport, port):
        check(1024 <= value <= 65535 and value not in (5432, 55440))
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((HOST, value))
    home = root / ('fixture-' + secrets.token_hex(6))
    home.mkdir()
    env = {
        k: os.environ[k]
        for k in (
            'SystemRoot',
            'WINDIR',
            'SystemDrive',
            'COMSPEC',
            'PATHEXT',
            'NUMBER_OF_PROCESSORS',
            'PROCESSOR_ARCHITECTURE',
        )
        if k in os.environ
    }
    system = Path(env['SystemRoot']) / 'System32'
    for key in ('APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'HOME', 'TEMP', 'TMP'):
        env[key] = str(home)
    env.update(
        PSModuleAnalysisCachePath=str(home / 'ModuleAnalysisCache'),
        PATH=str(system),
        PYTHONDONTWRITEBYTECODE='1',
        PGCONNECT_TIMEOUT='5',
        LC_ALL='C',
    )
    pg, python = runtime / 'PostgreSQL/bin', runtime / 'Python/python.exe'
    proc = dict(cwd=app, env=env, stdout=sp.DEVNULL, stderr=sp.DEVNULL, creationflags=sp.CREATE_NO_WINDOW)

    def table_digest():
        owned()
        digest = sp.run(
            [python, '-B', '-c', TABLES], stdin=sp.DEVNULL, timeout=90, check=True, **dict(proc, stdout=sp.PIPE)
        ).stdout.strip()
        check(re.fullmatch(rb'[0-9a-f]{64}', digest))
        return digest

    def owned():
        lines = checked_path(pid).read_text().splitlines()
        check(Path(lines[1]) == checked_path(db) and lines[3] == str(pgport))

    if mode == 'seed':
        check(not os.path.lexists(baseline) and not os.path.lexists(state / 'Docker'))
        check(not os.path.lexists(config / 'mail-env.ps1') and not os.path.lexists(config / 'backup-env.ps1'))
        check('PORTAL_MAIL_PAUSED' not in settings)
        with dev.open('a', encoding='ascii') as file:
            file.write("\n$env:PORTAL_MAIL_PAUSED = '1'\n")
        settings['PORTAL_MAIL_PAUSED'] = '1'
    check(not os.path.lexists(pid))
    try:
        sp.run(
            [
                system / 'WindowsPowerShell/v1.0/powershell.exe',
                '-NoProfile',
                '-NonInteractive',
                '-ExecutionPolicy',
                'RemoteSigned',
                '-File',
                install / 'Launchers/start-local.ps1',
                '-CheckOnly',
                '-Port',
                str(port),
            ],
            stdin=sp.DEVNULL,
            **proc,
            timeout=150,
            check=True,
        )
        owned()
        env.update(
            settings,
            PGHOSTADDR=HOST,
            PORTAL_RUNTIME=str(runtime),
            PORTAL_NATIVE_STATE_DIR=str(state),
            PRIVATE_ATTACHMENT_ROOT=str(state / 'Attachments'),
            PORTAL_PG_BIN=str(pg),
        )
        if mode == 'verify':
            check(table_digest() == baseline.read_bytes())
            passed('All database table names, row counts and contents match the pre-maintenance snapshot')
        sp.run([python, '-B', '-c', ORM, mode], input=password.encode('ascii'), **proc, timeout=90, check=True)
        if mode == 'verify':
            web = sp.Popen(
                [python, '-B', '-m', 'waitress', f'--listen={HOST}:{port}', 'config.pilot_wsgi:application'],
                stdin=sp.DEVNULL,
                **proc,
            )
            try:
                login(web, port, password)
            finally:
                if web.poll() is None:
                    web.terminate()
                web.wait(timeout=20)
            passed(
                'Original users, group, company, ticket, conversation, attachment digest, Docker isolation '
                'and paused mail'
            )
            # The login just changed audit and session rows. Record those changes for the next operation.
            baseline.write_bytes(table_digest())
        else:
            with baseline.open('xb') as output:
                output.write(table_digest())
    finally:
        if pid.exists():
            owned()
            sp.run(
                [pg / 'pg_ctl.exe', '-D', db, '-w', '-t', '45', '-m', 'fast', 'stop'],
                stdin=sp.DEVNULL,
                **proc,
                timeout=60,
                check=True,
            )
        check(not pid.exists())
    if mode == 'seed':
        lines = dev.read_text(encoding='ascii').splitlines()
        dev.write_text(
            ''.join(line + '\n' for line in lines if 'PORTAL_FIRST_ADMIN_SHA256' not in line), encoding='ascii'
        )
        code.unlink()
        with (config / 'mail-env.ps1').open('x', encoding='ascii') as file:
            file.write("$env:MAIL_SENT_FOLDER = 'TrialSent'\n")
        (state / 'Docker').mkdir()
        sentinel.write_bytes(sentinel_data)
        passed('Synthetic native portal verified and stopped, historical encrypted backup and Docker sentinel present')


def seed(root: Path) -> str:
    password = secrets.token_urlsafe(32)
    trial(root, password, 'seed')
    return password


def verify(root: Path, password: str, imported=False):
    trial(root, password, 'verify', imported)
