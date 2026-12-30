"""One-shot end-to-end test of a disposable, unclaimed installer trial."""

import hashlib
import http.client
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys
import time
from urllib.parse import urlencode

WORK = Path(__file__).resolve().parents[1] / 'work'
HOST = '127.0.0.1'
STAGE = 'checking disposable installation'


def check(condition):
    if not condition:
        raise ValueError('Trial precondition or verification failed')


def passed(label):
    print('PASS', label, flush=True)


def checked_path(path):
    check(path.resolve(strict=True) == path)
    for part in (path, *path.parents):
        check(not part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return path


def check_tree(folder):
    checked_path(folder)
    with os.scandir(folder) as entries:
        for item in entries:
            info = os.lstat(item.path)
            check(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            if stat.S_ISDIR(info.st_mode):
                check_tree(Path(item.path))
            else:
                check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)


def exercise_http(web, port, code, code_file, open_background):
    global STAGE
    cookies = SimpleCookie()

    def request(path, form=None):
        check(web.poll() is None and path.startswith('/') and not path.startswith('//'))
        conn = http.client.HTTPConnection(HOST, port, timeout=15)
        try:
            headers = {'Cookie': '; '.join(f'{k}={v.value}' for k, v in cookies.items() if v.value)}
            if form is not None:
                headers.update({'Content-Type': 'application/x-www-form-urlencoded', 'Origin': f'http://{HOST}:{port}'})
            conn.request('GET' if form is None else 'POST', path, None if form is None else urlencode(form), headers)
            response = conn.getresponse()
            for cookie in response.headers.get_all('Set-Cookie', []):
                cookies.load(cookie)
            return response.status, response.read(), response.getheader('Location')
        finally:
            conn.close()

    def post(path, fields):
        status, html, _ = request(path)
        check(status == 200 and 'csrftoken' in cookies)
        token = re.search(rb'name="csrfmiddlewaretoken"\s+value="([a-zA-Z0-9]+)"', html)
        check(token)
        return request(path, dict(fields, csrfmiddlewaretoken=token[1].decode()))

    STAGE = 'checking installed Waitress login and CSS'
    login = '/accounts/login/'
    claim = '/accounts/first-admin/'
    deadline = time.monotonic() + 35
    while True:
        try:
            status, html, _ = request(login)
            check(status == 200 and b'name="ticket-portal"' in html and claim.encode() in html)
            break
        except ConnectionRefusedError:
            check(time.monotonic() < deadline)
            time.sleep(0.3)
    status, html, _ = request('/static/portal.css')
    check(status == 200 and b'body' in html)
    passed('Loopback Waitress login, CSS and first administrator link')

    STAGE = 'testing the installed background launcher against the running trial'
    check(web.poll() is None)
    open_background()
    check(web.poll() is None and request(login)[0] == 200)
    passed('Background launcher recognized the running loopback portal')

    STAGE = 'creating the first administrator through the HTTP form'
    check(code_file.is_file())
    user = 'install_trial'
    password = secrets.token_urlsafe(30)
    status, _, location = post(
        claim,
        dict(username=user, email='trial@example.invalid', password1=password, password2=password, setup_code=code),
    )
    check(status == 302 and location == login)
    STAGE = 'checking setup code removal and refusal of repeat setup'
    check(not os.path.lexists(code_file))
    check(request(claim)[0] == 404)
    passed('First administrator claimed once, setup code removed and repeat setup refused')
    STAGE = 'authenticating via the HTTP form'
    status, _, path = post(login, dict(username=user, password=password))
    check(status == 302 and 'sessionid' in cookies)
    for _ in range(5):
        status, html, path = request(path)
        if status == 200:
            break
        check(status in (301, 302))
    check(status == 200 and b'id="portal-shell"' in html)
    passed('CSRF-protected sign-in and authenticated portal')


def main(root):
    global STAGE
    check(sys.platform == 'win32' and root.is_absolute() and root.parent == WORK)
    check(WORK.parent.name == 'installer' and re.fullmatch(r'TSS-Trial-[A-Za-z0-9_-]+', root.name))
    checked_path(root)
    install = root / 'Program Files/Ticket Support System'
    state = root / 'ProgramData/Ticket Support System'
    app = install / 'Application'
    runtime = install / 'Runtime'
    pg = runtime / 'PostgreSQL/bin'
    python = runtime / 'Python/python.exe'
    cluster = state / 'Database'
    config = state / 'Configuration'
    key = state / 'Recovery/backup-identity.txt'
    files = state / 'Attachments'
    check_tree(install)
    check_tree(state)
    marker = (app / '.local/state-dir.txt').read_text(encoding='utf-8-sig').strip()
    check(Path(marker) == state and (cluster / 'PG_VERSION').read_text().strip() == '17')
    check(not (cluster / 'postmaster.pid').exists() and not list(files.iterdir()))
    check(not (app / '.env').exists())
    check(not any((config / f).exists() for f in ('mail-env.ps1', 'backup-env.ps1', 'mail-settings.json')))
    check((state / 'Backups/initial.age').read_bytes().startswith(b'age-encryption.org/v1\n'))
    check(not (state / 'Backups/weekly').exists() and key.is_file())

    settings = {}
    for line in (config / 'dev-env.ps1').read_text(encoding='ascii').splitlines():
        match = re.fullmatch(r"\$env:([A-Z0-9_]+) = '([a-zA-Z0-9_.:,/-]+)'", line)
        check(match and match[1] not in settings)
        settings[match[1]] = match[2]
    code_file = config / 'first-admin.txt'
    code = code_file.read_text(encoding='ascii').strip()
    webport = int((config / 'web-port.txt').read_text(encoding='ascii').strip())
    pgport = int(settings['PGPORT'])
    check(1024 <= webport <= 65535 and 1024 <= pgport <= 65535 and webport != pgport)
    check(pgport not in (5432, 55440) and webport not in (5432, 55440))
    fixed = dict(
        PGHOST=HOST,
        PGHOSTADDR=HOST,
        PGPORT=str(pgport),
        PGDATABASE='support_portal',
        PGUSER='support_portal',
        DJANGO_SETTINGS_MODULE='config.pilot',
        DJANGO_DEBUG='0',
        DJANGO_ALLOWED_HOSTS='localhost,127.0.0.1',
        PORTAL_BASE_URL=f'http://{HOST}:{webport}',
        PORTAL_FIRST_ADMIN_SHA256=hashlib.sha256(code.encode()).hexdigest(),
    )
    check(set(settings) == set(fixed) | {'PGPASSWORD', 'DJANGO_SECRET_KEY'})
    check(fixed.items() <= settings.items() and len(code) >= 24)
    for port in (pgport, webport):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((HOST, port))

    home = root / 'ExerciseScratch'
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
    for name in ('TEMP', 'TMP', 'USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA'):
        env[name] = str(home)
    env.update(
        PSModuleAnalysisCachePath=str(home / 'ModuleAnalysisCache'),
        PATH=str(system),
        PORTAL_MAIL_PAUSED='1',
        PORTAL_MAIL_ENABLED='0',
        PGCONNECT_TIMEOUT='5',
        PYTHONDONTWRITEBYTECODE='1',
        LC_ALL='C',
    )
    process = dict(
        cwd=app,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )

    # Both launchers start with a clean environment, before adding trial credentials for Waitress.
    launcher_process = dict(process, env=env.copy())
    powershell = [
        system / 'WindowsPowerShell/v1.0/powershell.exe',
        '-NoProfile',
        '-NonInteractive',
        '-ExecutionPolicy',
        'RemoteSigned',
        '-File',
    ]

    def open_background():
        subprocess.run(
            [*powershell, install / 'Launchers/open.ps1', '-Background'], **launcher_process, timeout=45, check=True
        )

    def run(*args, timeout=120):
        subprocess.run(args, **process, timeout=timeout, check=True)

    def cluster_id():
        info = subprocess.check_output(
            [pg / 'pg_controldata.exe', cluster],
            cwd=app,
            env=env,
            stderr=subprocess.DEVNULL,
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return re.search(rb'Database system identifier:\s*(\d+)', info)[1]

    identity = cluster_id()
    check(identity.isdigit())
    pidfile = cluster / 'postmaster.pid'

    def same_cluster():
        rows = checked_path(pidfile).read_text().splitlines()
        check(Path(rows[1]) == checked_path(cluster) and rows[3] == str(pgport) and cluster_id() == identity)

    STAGE = 'checking the installed Windows launcher'
    try:
        run(*powershell, install / 'Launchers/start-local.ps1', '-CheckOnly', '-Port', str(webport))
        same_cluster()
        check(any((state / 'Logs').glob('launcher-*.log')))
        passed('Installed Windows launcher and dedicated PostgreSQL instance')
        age = runtime / 'Tools/age/age.exe'
        env.update(
            settings,
            PORTAL_RUNTIME=str(runtime),
            PORTAL_NATIVE_STATE_DIR=str(state),
            PRIVATE_ATTACHMENT_ROOT=str(files),
            PORTAL_PG_BIN=str(pg),
            PORTAL_BACKUP_AGE=str(age),
            PORTAL_BACKUP_RECIPIENTS=str(state / 'Recovery/backup-recipient.txt'),
        )
        STAGE = 'confirming restricted PostgreSQL role and unclaimed trial'
        run(
            python,
            '-B',
            '-c',
            """
import os, psycopg
with psycopg.connect(connect_timeout=5) as conn:
    row=conn.execute("SELECT current_database(), current_user, host(inet_server_addr()),\
 inet_server_port(), rolsuper, rolcreatedb, rolcreaterole\
 FROM pg_roles WHERE rolname=current_user").fetchone()
    assert row == ('support_portal','support_portal','127.0.0.1',int(os.environ['PGPORT']),False,True,False)
    from pathlib import Path
    pg_started = int((Path(os.environ['PORTAL_NATIVE_STATE_DIR'])/'Database/postmaster.pid')\
.read_text().splitlines()[2])
    assert abs(conn.execute("SELECT extract(epoch FROM pg_postmaster_start_time())").fetchone()[0] - pg_started) < 2
    assert conn.execute("SELECT count(*) FROM accounts_user").fetchone()[0] == 0
""",
        )
        passed('Fresh empty database and restricted application role')
        web = subprocess.Popen(
            [python, '-B', '-m', 'waitress', f'--listen={HOST}:{webport}', 'config.pilot_wsgi:application'], **process
        )
        try:
            exercise_http(web, webport, code, code_file, open_background)
        finally:
            if web.poll() is None:
                web.terminate()
            web.wait(timeout=15)

        STAGE = 'backing up trial records and synthetic file'
        same_cluster()
        sample = files / secrets.token_hex(16)
        sample_data = secrets.token_bytes(1024)
        with sample.open('xb') as stream:
            stream.write(sample_data)
        run(python, '-B', 'scripts/weekly_backup.py', '--runtime', runtime)
        (saved,) = (state / 'Backups/weekly').glob('*/*.age')
        archive = saved.read_bytes()
        check(archive.startswith(b'age-encryption.org/v1\n'))
        check(json.loads(saved.with_suffix('.json').read_text())['sha256'] == hashlib.sha256(archive).hexdigest())
        passed('Encrypted backup archive and checksum')
        STAGE = 'restoring and comparing isolated database and synthetic file'
        same_cluster()
        restore = state / 'Recovery/restored'
        run(
            python,
            '-B',
            'scripts/recovery.py',
            '--age',
            age,
            '--pg-bin',
            pg,
            'restore',
            '--backup',
            saved,
            '--identity',
            key,
            '--database',
            'support_restore_trial',
            '--files',
            restore,
        )
        check((restore / sample.name).read_bytes() == sample_data)
        verified = restore.parent / 'support_restore_trial-verified.json'
        meta = json.loads(verified.read_text(encoding='utf8'))
        check(meta['tables']['accounts_user']['count'] == 1)
        run(
            python,
            '-B',
            '-c',
            """
import json, os
from pathlib import Path
from scripts.recovery import database_state
verified=Path(os.environ['PORTAL_NATIVE_STATE_DIR'])/'Recovery/support_restore_trial-verified.json'
assert database_state('support_portal') == database_state('support_restore_trial')\
 == json.loads(verified.read_text())['tables']
""",
        )
        passed(
            f"Original and restored row counts and checksums match for {len(meta['tables'])} tables and synthetic file"
        )
    finally:
        if pidfile.exists():
            same_cluster()
            run(pg / 'pg_ctl.exe', '-D', cluster, '-w', '-t', '45', '-m', 'fast', 'stop', timeout=60)
        check(not pidfile.exists())
        passed('Temporary database stopped')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('Expected one absolute TSS-Trial- directory directly under installer/work.')
    try:
        main(Path(sys.argv[1]))
    except Exception as error:
        sys.exit(f'FAILED while {STAGE} ({type(error).__name__}).')
