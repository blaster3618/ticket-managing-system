"""One dated, encrypted weekly backup; scheduling belongs to the local launcher."""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
from types import SimpleNamespace

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from config.runtime_guard import single_instance
from config.production_paths import storage_layout
from scripts import recovery

NAME = re.compile(r'weekly-\d{4}-\d{2}-\d{2}_\d{12}Z\.age')


def database_key():
    return json.dumps(
        [
            os.environ.get(k, default)
            for k, default in [('PGHOST', '127.0.0.1'), ('PGPORT', '5432'), ('PGDATABASE', 'support_portal')]
        ]
    )


def backup_directory(project=PROJECT):
    backups = storage_layout(project).backups
    root = backups / 'weekly' / hashlib.sha256(database_key().encode()).hexdigest()[:16]
    if root.resolve() != root:
        raise ValueError('Managed backups must stay inside the configured backup directory.')
    return root


def successful_backups(project):
    root = backup_directory(project)
    if root.is_symlink():
        raise ValueError('The managed backup directory must not be a link.')
    results = []
    for archive in root.glob('weekly-*.age'):
        marker = archive.with_suffix('.json')
        if (
            not NAME.fullmatch(archive.name)
            or archive.is_symlink()
            or not archive.is_file()
            or marker.is_symlink()
            or not marker.is_file()
        ):
            continue
        try:
            data = json.loads(marker.read_text(encoding='utf-8'))
            completed = datetime.fromisoformat(data['completed_at'])
            if (
                completed.tzinfo is not None
                and data['archive'] == archive.name
                and data['sha256'] == recovery.digest(archive)
            ):
                results.append((completed, archive))
        except (ValueError, KeyError, TypeError):
            continue
    return sorted(results)


def due_at(project=PROJECT, now=None):
    backups = successful_backups(project)
    return backups[-1][0] + timedelta(days=7) if backups else (now or datetime.now(timezone.utc))


def configuration(project, runtime):
    runtime = Path(runtime)
    storage = storage_layout(project)
    age = Path(os.environ.get('PORTAL_BACKUP_AGE') or runtime / '.local/tools/age/age/age.exe')
    recipients = Path(
        os.environ.get('PORTAL_BACKUP_RECIPIENTS')
        or storage.recipient
        or runtime / '.local/stage6/backup-recipient.txt'
    )
    pg_bin = Path(os.environ.get('PORTAL_PG_BIN') or runtime / '.local/pgsql/bin')
    pg_dump = pg_bin / ('pg_dump.exe' if os.name == 'nt' else 'pg_dump')
    for label, path in [('age encryption tool', age), ('backup public recipient', recipients), ('pg_dump', pg_dump)]:
        if not path.is_file():
            raise ValueError(f'Missing {label}: {path}')
    if not storage.files.is_dir():
        raise ValueError(f'Private attachment directory is missing: {storage.files}')
    return SimpleNamespace(
        age=age,
        recipients=recipients,
        pg_bin=pg_bin,
        files=storage.files,
        mail_settings=storage.mail_settings,
        coordinated=True,
        quiesced=False,
    )


def cleanup_incomplete(project=PROJECT):
    """Called under the backup instance lock; retain logs, discard partial plaintext."""
    root = backup_directory(project).resolve()
    for path in root.glob('portal-backup-*'):
        if path.is_dir() and path.resolve() == path and not path.is_symlink():
            shutil.rmtree(path)


def run_backup(project, runtime, now=None, *, connection=None):
    args = configuration(project, runtime)
    with single_instance('weekly-backup:' + database_key()):
        root = backup_directory(project)
        if root.is_symlink():
            raise ValueError('The managed backup directory must not be a link.')
        root.mkdir(parents=True, exist_ok=True)
        cleanup_incomplete(project)
        args.output = root / (now or datetime.now(timezone.utc)).strftime('weekly-%Y-%m-%d_%H%M%S%fZ.age')
        recovery.backup(args, connection=connection)
        completed = now or datetime.now(timezone.utc)
        marker = args.output.with_suffix('.json')
        temporary = marker.with_suffix('.json.tmp')
        temporary.write_text(
            json.dumps(
                {
                    'archive': args.output.name,
                    'completed_at': completed.isoformat(),
                    'sha256': recovery.digest(args.output),
                },
                indent=2,
            ),
            encoding='utf-8',
        )
        temporary.replace(marker)
        # Only a newly completed, verified backup permits pruning our managed pairs.
        for _, old in successful_backups(project)[:-10]:
            old.unlink()
            old.with_suffix('.json').unlink()
        print(
            f'Weekly backup completed at {completed.isoformat()}; retaining the latest 10 successful copies.',
            flush=True,
        )
        return args.output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--check-config', action='store_true')
    args = parser.parse_args()
    try:
        if args.check_config:
            configuration(PROJECT, args.runtime)
            backup_directory()
            print('Weekly encrypted backup configuration is available.')
        else:
            run_backup(PROJECT, args.runtime)
    except Exception as error:
        # No database DSN or SMTP exception text is written to shared diagnostics.
        import traceback

        traceback.print_tb(error.__traceback__)
        print(
            f'Weekly backup or retention failed ({type(error).__name__}); completed archives remain available.',
            file=sys.stderr,
        )
        if isinstance(error, ValueError):
            print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
