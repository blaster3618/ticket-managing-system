"""Exercise the verified archive using disposable loopback services and generated fixtures."""

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
import tempfile
import time
import zipfile
from application import ROOT, REVISION, require
from package import CANDIDATE, NAME, MANIFEST, inspect, sha
from python_runtime import digest
import application


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def unpack(zfile, destination):
    with zipfile.ZipFile(zfile) as z:
        info = json.loads(z.read(MANIFEST))
        require(info['source_commit'] == REVISION and info['configured'] is False, 'Unexpected manifest')
        hashes = info['file_sha256']
        require(len(z.namelist()) == len(hashes) + 1 and set(z.namelist()) == set(hashes) | {MANIFEST}, 'Extra member')
        for item in z.infolist():
            file = destination / item.filename
            require(
                file.resolve() == file
                and file.is_relative_to(destination)
                and ':' not in item.filename
                and '\\' not in item.filename
                and '..' not in file.parts,
                'Bad path in staged ZIP',
            )
            data = z.read(item)
            if item.filename != MANIFEST:
                require(sha(data) == hashes[item.filename], 'Bad file digest')
            file.parent.mkdir(exist_ok=True, parents=True)
            with file.open('xb') as f:
                f.write(data)
    print('All archive files verified after relocation.', flush=True)
    return info


def test(folder, install):
    app = install / 'Application'
    runtime = install / 'Runtime'
    python = runtime / 'Python/python.exe'
    pg = runtime / 'PostgreSQL/bin'
    age = runtime / 'Tools/age/age.exe'
    helper = ROOT / 'work/age/age-keygen.exe'
    require(
        digest(helper) == '79a2c0a7be8146525a883ce1e2614289f158bc33607e4d5d7f9b4cad6056ef43', 'Unexpected test tool'
    )
    state = folder / 'Disposable data'
    files = state / 'Attachments'
    cluster = state / 'Database'
    key = state / 'Recovery/backup-identity.txt'
    recipient = state / 'Recovery/backup-recipient.txt'
    log = state / 'Logs/postgres.log'
    home = folder / 'Scratch'
    home.mkdir()
    root = Path(os.environ['SystemRoot'])
    ps = root / 'System32/WindowsPowerShell/v1.0/powershell.exe'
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
    for k in ('TEMP', 'TMP', 'APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'HOME'):
        env[k] = str(home)
    env.update(
        PATH=str(root / 'System32'),
        PYTHONDONTWRITEBYTECODE='1',
        PORTAL_MAIL_PAUSED='1',
        PORTAL_MAIL_ENABLED='0',
        PGCONNECT_TIMEOUT='5',
        PGHOST='127.0.0.1',
        PGHOSTADDR='127.0.0.1',
        PGPORT=str(free_port()),
        PGUSER='stage3_local',
        PGDATABASE='support_pilot_trial',
        PGPASSWORD=secrets.token_urlsafe(28),
        DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
        DJANGO_SETTINGS_MODULE='config.pilot',
        DJANGO_ALLOWED_HOSTS='localhost,127.0.0.1',
        DJANGO_DEBUG='0',
    )
    require(env['PGPORT'] not in ('5432', '55440', '8080'), 'Unsafe test port')
    setup_code = secrets.token_urlsafe(22)
    env['PORTAL_FIRST_ADMIN_SHA256'] = hashlib.sha256(setup_code.encode()).hexdigest()
    launcher = [
        ps,
        '-NoProfile',
        '-NonInteractive',
        '-ExecutionPolicy',
        'RemoteSigned',
        '-File',
        install / 'Launchers/start-local.ps1',
        '-CheckOnly',
    ]

    def run(args, label, fail=False, timeout=90):
        # Child servers must not inherit pipes that delay waiting for pg_ctl.
        with tempfile.TemporaryFile(dir=home) as output:
            ret = subprocess.run(
                args,
                cwd=app,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
            output.seek(0)
            result = output.read().decode('utf-8', errors='replace')
        if (ret.returncode != 0) != fail:
            for hide in (env['PGPASSWORD'], env['DJANGO_SECRET_KEY'], setup_code, env['PORTAL_FIRST_ADMIN_SHA256']):
                result = result.replace(hide, '[private]')
            result = re.sub(r'(?i)(age1[a-z0-9]+|age-secret-key-\S+|password\s*=.+)', '[private]', result)
            print(result[-1300:].encode('ascii', 'replace').decode())
            raise RuntimeError(label + ' returned ' + str(ret.returncode))
        print('PASS', label, flush=True)
        return result

    require(
        'package is unconfigured' in run(launcher, 'Unconfigured launcher refuses startup', True),
        'Missing safe startup message',
    )
    require(not (app / '.local').exists(), 'Unconfigured launcher wrote into the application')
    for sub in ('Database', 'Attachments', 'Logs', 'Configuration', 'Recovery', 'Backups'):
        (state / sub).mkdir(parents=True)
    (app / '.local').mkdir()
    (app / '.local/state-dir.txt').write_text(str(state), encoding='utf8')
    (state / 'Configuration/dev-env.ps1').write_text(
        '# This isolated test supplies settings via its environment.\n', encoding='ascii'
    )
    env.update(
        PORTAL_NATIVE_STATE_DIR=str(state),
        PRIVATE_ATTACHMENT_ROOT=str(files),
        PORTAL_RUNTIME=str(runtime),
        PORTAL_PG_BIN=str(pg),
        PORTAL_BACKUP_AGE=str(age),
        PORTAL_BACKUP_RECIPIENTS=str(recipient),
    )
    run([helper, '-pq=false', '-o', key], 'Generate disposable browser-compatible recovery identity')
    require(
        any(re.fullmatch(rb'AGE-SECRET-KEY-1[A-Z0-9]{58}', ln) for ln in key.read_bytes().splitlines()),
        'Wrong backup key format',
    )
    recipient.write_text(
        run([helper, '-y', key], 'Derive disposable public recipient').strip() + '\n', encoding='ascii'
    )
    # The password lives only inside this short-lived database and its test environment.
    pw = home / 'init.pw'
    pw.write_text(env['PGPASSWORD'] + '\n', encoding='ascii')
    try:
        run(
            [
                pg / 'initdb.exe',
                '-D',
                cluster,
                '--encoding=UTF8',
                '--locale=C',
                '--auth=scram-sha-256',
                '-U',
                env['PGUSER'],
                '--pwfile',
                pw,
                '--no-sync',
            ],
            'Initialize empty PostgreSQL on private test storage',
        )
    finally:
        pw.unlink(missing_ok=True)
    ctl = [pg / 'pg_ctl.exe', '-D', cluster, '-t', '45', '-w']
    port = env['PGPORT']

    def same_cluster():
        pid = (cluster / 'postmaster.pid').read_text().splitlines()
        require(
            Path(pid[1]) == cluster and pid[3] == port and cluster.resolve() == cluster,
            'Unexpected PostgreSQL instance',
        )

    try:
        run([*ctl, '-l', log, '-o', '-h 127.0.0.1 -p ' + port, 'start'], 'Start temporary loopback PostgreSQL')
        same_cluster()
        run([pg / 'createdb.exe', env['PGDATABASE']], 'Create disposable database')
        run([python, '-B', 'manage.py', 'migrate', '--noinput', '--verbosity', '0'], 'Migrate a fresh blank database')
        run([python, '-B', 'manage.py', 'check'], 'Django system checks')
        run([python, '-B', 'manage.py', 'migrate', '--check', '--noinput'], 'Verify no pending migrations')
        run([*ctl, '-m', 'fast', 'stop'], 'Stop temporary cluster before packaged cold start')
        result = run(launcher, 'Packaged Windows launcher cold start and backup check')
        require('Weekly encrypted backup configuration is available' in result, 'Launcher missed backup checks')
        same_cluster()
        run(launcher, 'Packaged launcher reuses correct database')
        require(any((state / 'Logs').glob('launcher-*.log')), 'Missing external launcher log')
        httpport = free_port()
        require(httpport not in (5432, 55440, 8080), 'Unexpected web port')
        web = subprocess.Popen(
            [python, '-B', '-m', 'waitress', '--listen=127.0.0.1:' + str(httpport), 'config.pilot_wsgi:application'],
            env=env,
            cwd=app,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for path, marker in [
                ('/accounts/login/', b'name="ticket-portal"'),
                ('/static/portal.css', b'body'),
                ('/accounts/first-admin/', b'setup_code'),
            ]:
                deadline = time.monotonic() + 25
                while True:
                    conn = http.client.HTTPConnection('127.0.0.1', httpport, timeout=4)
                    try:
                        require(web.poll() is None, 'Waitress exited unexpectedly')
                        conn.request('GET', path, headers={'Host': '127.0.0.1'})
                        response = conn.getresponse()
                        body = response.read()
                        require(
                            response.status == 200 and marker in body,
                            'Failed HTTP check for ' + path + ' status ' + str(response.status),
                        )
                        break
                    except OSError:
                        if time.monotonic() > deadline:
                            raise
                        time.sleep(0.25)
                    finally:
                        conn.close()
            print('PASS Waitress HTTP login, static CSS and unclaimed admin form', flush=True)
        finally:
            if web.poll() is None:
                web.terminate()
            web.wait(timeout=12)
        env['STAGE_CODE'] = setup_code
        run(
            [
                python,
                '-B',
                '-c',
                """
import os, django, secrets, io
django.setup()
from django.test import Client
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.conf import settings
from pathlib import Path
from accounts.database_restore import RestoreForm
from PIL import Image
from pypdf import PdfWriter,PdfReader
from mail_integration.configuration import configuration_path
from scripts.weekly_backup import configuration
from django.db import connection
state=Path(os.environ['PORTAL_NATIVE_STATE_DIR'])
assert settings.PRIVATE_ATTACHMENT_ROOT==state/'Attachments'
assert configuration_path()==state/'Configuration/mail-settings.json'
cfg=configuration(settings.BASE_DIR,os.environ['PORTAL_RUNTIME'])
assert cfg.recipients==state/'Recovery/backup-recipient.txt'
assert settings.PORTAL_MAIL_PAUSED and not settings.PORTAL_MAIL_ENABLED
with connection.cursor() as c:
    c.execute('select current_database(), inet_server_port()')
    assert c.fetchone()==(os.environ['PGDATABASE'],int(os.environ['PGPORT']))
client=Client(HTTP_HOST='localhost')
password=secrets.token_urlsafe(20)
assert get_user_model().objects.count()==0
data=dict(username='isolated_admin',email='trial@example.invalid',"""
                """password1=password,password2=password,setup_code=os.environ['STAGE_CODE'])
assert client.post('/accounts/first-admin/',data).status_code==302
admin=get_user_model().objects.get(is_superuser=True)
assert admin.check_password(password)
assert client.get('/accounts/first-admin/').status_code==404
login=client.post('/accounts/login/',{'username':'isolated_admin','password':password})
assert login.status_code==302 and client.session.get('_auth_user_id')==str(admin.pk), 'Form sign-in failed'
page=client.get('/',follow=True)
assert page.status_code==200 and page.wsgi_request.user.is_authenticated,'Signed-in portal unavailable'
key=(state/'Recovery/backup-identity.txt').read_bytes()
form=RestoreForm(admin,False)
form.cleaned_data={'identity':SimpleUploadedFile('backup-identity.txt',key)}
assert form.clean_identity().startswith(b'AGE-SECRET-KEY-1')
html=render_to_string('mail_integration/portal_email.html',dict(subject='Preview', paragraphs=[['Preview']]))
assert 'Ticket Support' in html and 'cid:' not in html
buf=io.BytesIO()
Image.new('RGB',(4,4)).save(buf,format='PNG')
assert Image.open(buf).size==(4,4)
buf=io.BytesIO()
writer=PdfWriter()
writer.add_blank_page(width=10,height=10)
writer.write(buf)
assert len(PdfReader(buf).pages)==1
""",
            ],
            'Disposable first admin, authenticated portal, key validation, email preview, PNG and PDF',
        )
        env.pop('STAGE_CODE')
        sample = files / secrets.token_hex(16)
        sample.write_bytes(secrets.token_bytes(1024))
        run([python, '-B', 'scripts/weekly_backup.py', '--runtime', runtime], 'Create encrypted application backup')
        saved = list((state / 'Backups/weekly').glob('*/*.age'))
        require(
            len(saved) == 1 and json.loads(saved[0].with_suffix('.json').read_text())['sha256'] == digest(saved[0]),
            'Missing verified weekly backup',
        )
        restored = state / 'Recovery/restored'
        result = run(
            [
                python,
                '-B',
                'scripts/recovery.py',
                '--age',
                age,
                '--pg-bin',
                pg,
                'restore',
                '--backup',
                saved[0],
                '--identity',
                key,
                '--database',
                'support_restore_trial',
                '--files',
                restored,
            ],
            'Restore and verify database tables in second disposable database',
        )
        require(
            'Verified isolated restore' in result and digest(restored / sample.name) == digest(sample),
            'Restored upload differs',
        )
        meta = json.loads((restored.parent / 'support_restore_trial-verified.json').read_text())
        require(meta['tables']['accounts_user']['count'] == 1, 'Synthetic administrator missing')
        print('PASS all restored tables, test account and synthetic attachment', flush=True)
        return len(meta['tables'])
    finally:
        if (cluster / 'postmaster.pid').exists():
            same_cluster()
            run([*ctl, '-m', 'fast', 'stop'], 'Clean shutdown of test cluster')
        require(not (cluster / 'postmaster.pid').exists(), 'Temporary cluster still running')


def main(expected_hash):
    require(
        CANDIDATE.resolve() == CANDIDATE and digest(CANDIDATE) == expected_hash,
        'Archive does not match approved digest',
    )
    work = ROOT / 'work'
    require(work.resolve() == work, 'Unexpected work path')
    folder = Path(tempfile.mkdtemp(prefix='trial-', dir=work))
    require(
        folder.resolve() == folder and folder.parent == work and folder.name.startswith('trial-'),
        'Unexpected trial path',
    )
    install = folder / 'Program Files/Ticket Support System'
    try:
        if os.environ.get('GITHUB_ACTIONS') == 'true':
            # Hosted Windows runs elevated, but PostgreSQL discards the Administrators group.
            # Give only this runner's user SID modify access inside the new disposable trial.
            system = Path(os.environ['SystemRoot']) / 'System32'
            identity = subprocess.check_output([system / 'whoami.exe', '/user', '/fo', 'csv', '/nh'])
            sid = re.search(rb',"(S-1-5-21-(?:\d+-){3}\d+)"\s*$', identity)
            require(sid is not None, 'Expected a Windows runner account SID')
            subprocess.run(
                [system / 'icacls.exe', folder, '/grant', f'*{sid[1].decode("ascii")}:(OI)(CI)M'],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        install.mkdir(parents=True)
        meta = unpack(CANDIDATE, install)
        count = test(folder, install)
        require(
            set((install / 'Application/.local').iterdir()) == {install / 'Application/.local/state-dir.txt'},
            'Unexpected app-local state',
        )
        require(
            not (install / 'Application/private-attachments').exists(), 'Private attachments written in application'
        )
        print('PASS isolated runtime, all writes directed to disposable data', flush=True)
    finally:
        require(
            not (folder / 'Disposable data/Database/postmaster.pid').exists(),
            'Server may still be active. Preserving test folder.',
        )
        require(
            folder.resolve() == folder and folder.parent == work and folder.name.startswith('trial-'),
            'Refusing to remove mismatched path',
        )
        for base, dirs, files in os.walk(folder, followlinks=False):
            for name in dirs:
                require(
                    not (Path(base) / name).lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    'Unsafe link in trial folder',
                )
        shutil.rmtree(folder)
        print('Disposable test directory removed.', flush=True)
    require(digest(CANDIDATE) == expected_hash, 'Candidate changed during tests')
    target = ROOT / 'dist' / NAME
    require(target.resolve() == target and not target.exists(), 'Existing or redirected output')
    with CANDIDATE.open('rb') as src, target.open('xb') as dst:
        shutil.copyfileobj(src, dst)
    require(digest(target) == expected_hash, 'Archive copy failed validation')
    with (target.parent / (NAME + '.sha256')).open('x', encoding='ascii', newline='\n') as file:
        file.write(expected_hash + '  ' + NAME + '\n')
    report = {
        'stage': '3A',
        'source_commit': REVISION,
        'archive': NAME,
        'sha256': expected_hash,
        'archive_bytes': target.stat().st_size,
        'application_and_runtime_files': len(meta['file_sha256']),
        'components': meta['components'],
        'prerequisites': meta['system_prerequisites'],
        'isolation': 'Temporary fresh PostgreSQL, random loopback ports, synthetic data, outbound mail disabled.',
        'verification': {
            'source_inventory': 'pass',
            'private_artifact_guards': 'pass',
            'archive_content_hashes': 'pass',
            'unconfigured_start_refused': 'pass',
            'database_initialization': 'pass',
            'migrations': 'pass',
            'cold_start_and_reuse': 'pass',
            'waitress_http': 'pass',
            'first_admin_login': 'pass',
            'png_pdf': 'pass',
            'encrypted_backup_and_restore': 'pass',
            'synthetic_database_tables_compared': count,
            'synthetic_file_byte_comparison': 'pass',
            'disposable_state_removed': 'pass',
        },
        'scope': 'Unconfigured native application payload. '
        'No installer, company data, host configuration or setup keys.',
    }
    with (target.parent / 'verification.json').open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2)
    print('Verified distribution:', NAME, expected_hash, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('sha256')
    main(parser.parse_args().sha256)
