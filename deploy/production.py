"""Production operations shared by Windows and Linux. Run from the selected release."""

import argparse
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
from pathlib import Path
import re
import sys
import time

from config.production_paths import storage_paths
from mail_integration.configuration import MAIL_KEYS

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    'DJANGO_SETTINGS_MODULE',
    'DJANGO_SECRET_KEY',
    'DJANGO_ALLOWED_HOSTS',
    'DJANGO_TRUST_PROXY_SSL',
    'PORTAL_BASE_URL',
    'PORTAL_PORT',
    'PORTAL_STATE_DIR',
    'PGHOST',
    'PGPORT',
    'PGDATABASE',
    'PGUSER',
    'PGPASSWORD',
    'PORTAL_PG_BIN',
    'PORTAL_BACKUP_AGE',
    'PORTAL_BACKUP_RECIPIENTS',
    'PORTAL_MAIL_PAUSED',
}
OPTIONAL = {
    'DJANGO_TIME_ZONE',
    'PRIVATE_ATTACHMENT_ROOT',
    'PORTAL_UPDATE_REPOSITORY',
    'PORTAL_UPDATE_PUBLIC_KEY',
    'PORTAL_UPDATE_AUTOMATIC',
    *MAIL_KEYS,
}


class DeploymentError(Exception):
    pass


def read_config(path):
    values = {}
    for line_no, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, sep, value = line.partition('=')
        if not sep or key not in REQUIRED | OPTIONAL or key in values:
            raise DeploymentError(f'Unknown, repeated or invalid setting on line {line_no}.')
        values[key] = value
    for key in sorted(REQUIRED):
        if not values.get(key, '').strip() or values[key].startswith('replace-with-'):
            raise DeploymentError(f'Configure {key} in the private environment file.')
    host = values['DJANGO_ALLOWED_HOSTS']
    if (
        len(host) > 253
        or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in host.split('.'))
        or values['PORTAL_BASE_URL'] != 'https://' + host
    ):
        raise DeploymentError('Use one lowercase DNS hostname and its matching HTTPS origin on port 443.')
    if values['DJANGO_SETTINGS_MODULE'] != 'config.production' or values['DJANGO_TRUST_PROXY_SSL'] != '1':
        raise DeploymentError('This mode requires config.production and a trusted HTTPS proxy.')
    for key in ('PGPORT', 'PORTAL_PORT'):
        if not values[key].isascii() or not values[key].isdigit() or not 0 < int(values[key]) <= 65535:
            raise DeploymentError(f'Invalid {key}.')
    for key in ('PORTAL_MAIL_PAUSED', 'PORTAL_MAIL_ENABLED', 'PORTAL_UPDATE_AUTOMATIC'):
        if values.get(key, '0') not in ('0', '1'):
            raise DeploymentError(f'{key} must be 0 or 1.')
    for key in ('PORTAL_PG_BIN', 'PORTAL_BACKUP_AGE', 'PORTAL_BACKUP_RECIPIENTS'):
        if not Path(values[key]).is_absolute():
            raise DeploymentError(f'Use an absolute path for {key}.')
    return values


def configure(path):
    values = read_config(path)
    # Don't inherit mail credentials, upload paths or a pilot configuration from a shell.
    for key in OPTIONAL - values.keys():
        os.environ.pop(key, None)
    os.environ.update(values, DJANGO_DEBUG='0', PGCONNECT_TIMEOUT='5', PYTHONDONTWRITEBYTECODE='1')
    state, uploads = storage_paths(ROOT)
    directory = path.resolve().parent
    for other in (ROOT, state, uploads):
        if directory.is_relative_to(other) or other.is_relative_to(directory):
            raise DeploymentError('Use a separate private configuration directory outside releases and data.')
    if not state.is_dir() or not uploads.is_dir():
        raise DeploymentError('Check PORTAL_STATE_DIR and the private attachment directory. Both must exist.')
    return state


def render_iis(path, output):
    if not output or output.name.lower() != 'web.config':
        raise DeploymentError('Specify --output with a new, dedicated IIS web.config path.')
    site = output.parent.resolve()
    state, uploads = storage_paths(ROOT)
    # Adding even the first web.config can change an existing site's behavior.
    for private in (ROOT, path.resolve().parent, state, uploads):
        if site.is_relative_to(private) or private.is_relative_to(site):
            raise DeploymentError('Keep the IIS root separate from the release, configuration and private data.')
    if not site.is_dir() or not site.name or any(site.iterdir()):
        raise DeploymentError('Use a new, empty directory dedicated to this IIS site.')
    template = (ROOT / 'deploy/windows/web.config.example').read_text(encoding='utf-8')
    with (site / output.name).open('x', encoding='utf-8') as file:
        file.write(
            template.replace('support.example.com', os.environ['DJANGO_ALLOWED_HOSTS']).replace(
                '127.0.0.1:8080', '127.0.0.1:' + os.environ['PORTAL_PORT']
            )
        )


def validate_mail():
    from django.conf import settings
    from mail_integration.configuration import settings as mail

    saved = mail.snapshot()
    if saved.error or saved.PORTAL_BASE_URL.rstrip('/') != settings.PORTAL_BASE_URL:
        if not settings.PORTAL_MAIL_PAUSED:
            raise DeploymentError('Pause mail and correct the stored email settings and portal address.')
        print('Mail paused. Correct the saved email settings and portal address before enabling delivery.')
    elif settings.PORTAL_MAIL_PAUSED:
        print('Mail delivery is paused by the host.')


def schema_check(allow_pending=False):
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    loader = executor.loader
    loader.check_consistent_history(connection)
    if set(loader.applied_migrations) - set(loader.disk_migrations):
        raise DeploymentError('Database contains migrations unknown to this release. Use an isolated restore.')
    pending = executor.migration_plan(loader.graph.leaf_nodes())
    if any(reverse for _, reverse in pending) or (pending and not allow_pending):
        raise DeploymentError('Schema differs. Review migrations before upgrading. Automatic downgrade is disabled.')


def publish_assets(state):
    from django.core.management import call_command

    # Keep the static directory's read ACL on updates. Never clear an unowned tree.
    target = state / 'staticfiles'
    marker = state / '.managed-staticfiles'
    if target.exists() and any(target.iterdir()) and not marker.is_file():
        raise DeploymentError('Refusing to replace an unmanaged staticfiles directory.')
    if any(p.is_symlink() or p.is_junction() for p in target.rglob('*')):
        raise DeploymentError('Links are not allowed in the public static directory.')
    if not marker.exists():
        marker.touch(exist_ok=False)
    call_command('collectstatic', clear=True, interactive=False, verbosity=0)
    if not (target / 'portal.css').is_file():
        raise DeploymentError('Static asset collection is incomplete.')


def probe_https(host):
    for path, token in (('/accounts/login/', b'csrfmiddlewaretoken'), ('/static/portal.css', None)):
        client = http.client.HTTPSConnection(host, timeout=8)
        try:
            client.request('GET', path, headers={'Cache-Control': 'no-cache'})
            response = client.getresponse()
            body = response.read(262144)
            if (
                response.status == 503
                and response.getheader('Retry-After') == '60'
                and b'A scheduled backup is in progress' in body
            ):
                return False
            if (
                response.status != 200
                or not body
                or (token and token not in body)
                or (token is None and response.headers.get_content_type() != 'text/css')
            ):
                raise DeploymentError(f'Unexpected HTTPS response for {path} (HTTP {response.status}).')
        finally:
            client.close()
    return True


def health(since):
    from django.db import connection
    from mail_integration.models import MailWorkerState
    from config.maintenance import MaintenanceBusy, shared_access

    try:
        with shared_access(connection):
            worker = MailWorkerState.objects.filter(pk=1).first()
    except MaintenanceBusy:
        return False
    if not probe_https(os.environ['DJANGO_ALLOWED_HOSTS']):
        return False
    now = datetime.now(timezone.utc)
    if (
        not worker
        or not worker.checked_at
        or worker.checked_at < now - timedelta(minutes=3)
        or worker.last_error
        or (since and (not worker.started_at or worker.started_at.timestamp() < since))
    ):
        raise DeploymentError('Mail/deadline worker is starting, stale or reporting an error. Check the worker log.')
    print('HTTPS, static assets, PostgreSQL and the mail/deadline worker are healthy.')
    return True


def check_ready(since):
    """Allow a new worker time to start, including a first-run encrypted backup."""
    from django.db import OperationalError

    started = time.monotonic()
    deadline = started + 120
    while True:
        try:
            if health(since):
                return 0
            if not since or time.monotonic() - started > 1920:
                print('Scheduled backup in progress. Retry after maintenance.')
                return 75
            deadline = time.monotonic() + 120
        except (DeploymentError, OSError, http.client.HTTPException, OperationalError):
            if not since or time.monotonic() >= deadline:
                raise
        time.sleep(4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument(
        'action',
        choices=(
            'describe',
            'render-iis',
            'run',
            'prepare',
            'initialize',
            'admin',
            'verify',
            'check',
            'backup',
            'publish',
            'upgrade',
        ),
    )
    parser.add_argument('--since', type=float)
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--installed-state', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    state = configure(args.config)
    if args.installed_state and args.installed_state != state:
        raise DeploymentError('Data directory changed. Check the installed deployment.')
    if args.action == 'describe':
        print(json.dumps({'state': str(state), 'port': int(os.environ['PORTAL_PORT'])}))
        return 0
    if args.action == 'render-iis':
        render_iis(args.config, args.output)
        return 0
    from scripts import weekly_backup
    from django.core.management import call_command
    import django

    django.setup()
    validate_mail()
    if args.action == 'run':
        from scripts import local_runtime

        if (state / 'stop.request').exists():
            return 0
        return local_runtime.main(
            [
                '--production',
                '--runtime',
                str(state),
                '--port',
                os.environ['PORTAL_PORT'],
                '--parent-pid',
                str(args.parent_pid or os.getppid()),
            ]
        )
    if args.action == 'check':
        return check_ready(args.since)
    backup = weekly_backup.configuration(ROOT, state)
    if args.action == 'backup':
        from scripts import recovery

        backup.output = (
            state / 'backups' / 'deployments' / datetime.now(timezone.utc).strftime('before-%Y%m%dT%H%M%S%fZ.age')
        )
        recovery.backup(backup)
        return 0
    if args.action == 'admin':
        call_command('createsuperuser')
        return 0
    call_command('check', deploy=True)
    if args.action == 'initialize':
        from django.db import connection

        if connection.introspection.table_names():
            raise DeploymentError('Initialize requires an empty database. Use verify for an existing portal.')
    else:
        schema_check(allow_pending=args.action in ('upgrade', 'prepare'))
    if args.action in ('initialize', 'upgrade'):
        call_command('migrate', interactive=False)
        schema_check()
    if args.action in ('initialize', 'publish', 'upgrade'):
        publish_assets(state)
    print(f'Production {args.action} completed.')
    return 0


def cli():
    try:
        sys.exit(main())
    except DeploymentError as error:
        sys.exit(str(error))
    except Exception as error:
        # Native driver exceptions can contain credentials or connection details.
        sys.exit(f'Production operation failed ({type(error).__name__}). Check paths, permissions and database access.')


if __name__ == '__main__':
    cli()
