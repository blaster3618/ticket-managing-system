"""Keep Django, the supervisor and standalone backup tools on the same storage."""

from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class StorageLayout:
    state: Path
    files: Path
    mail_settings: Path
    logs: Path
    backups: Path
    recipient: Path | None = None


def _external_directory(value, name, project):
    path = Path(value)
    if not path.is_absolute():
        raise ValueError(f'{name} must be an absolute directory.')
    path = path.resolve()
    if not path.name or path.is_relative_to(project) or project.is_relative_to(path):
        raise ValueError(f'{name} must be separate from the application directory.')
    if path.exists() and not path.is_dir():
        raise ValueError(f'{name} is not a directory.')
    return path


def _standard_paths(project, uploads):
    if (
        'PORTAL_STATE_DIR' not in os.environ
        or os.environ.get('DJANGO_SETTINGS_MODULE', 'config.production') != 'config.production'
    ):
        return project / '.local', Path(uploads or project / 'private-attachments')

    state = _external_directory(os.environ['PORTAL_STATE_DIR'], 'PORTAL_STATE_DIR', project)
    files = _external_directory(uploads or state / 'attachments', 'PRIVATE_ATTACHMENT_ROOT', project)
    if state.is_relative_to(files):
        raise ValueError('Private attachments must have a dedicated directory.')
    # The proxy serves only staticfiles. Reject links between public and private data.
    for name in ('staticfiles', 'mail-settings.json', 'backups', 'logs'):
        path = state / name
        if path.resolve() != path or files.is_relative_to(path):
            raise ValueError(f'Invalid or overlapping production storage path: {path}')
    return state, files


def native_pilot():
    return os.environ.get('DJANGO_SETTINGS_MODULE') == 'config.pilot' and 'PORTAL_NATIVE_STATE_DIR' in os.environ


def storage_layout(project):
    project = Path(project).resolve()
    uploads = os.environ.get('PRIVATE_ATTACHMENT_ROOT')
    if not native_pilot():
        state, files = _standard_paths(project, uploads)
        return StorageLayout(state, files, state / 'mail-settings.json', state / 'logs', state / 'backups')

    # A configured pilot must never silently start with a fresh or redirected data tree.
    value = os.environ['PORTAL_NATIVE_STATE_DIR']
    state = _external_directory(value, 'PORTAL_NATIVE_STATE_DIR', project)
    if state != Path(value) or not state.is_dir():
        raise ValueError('PORTAL_NATIVE_STATE_DIR must be an existing, canonical directory.')
    for name in ('Database', 'Attachments', 'Configuration', 'Recovery', 'Logs', 'Backups'):
        path = state / name
        if path.resolve() != path or not path.is_dir():
            raise ValueError(f'Missing or redirected native storage directory: {path}')
    files = state / 'Attachments'
    if uploads and Path(uploads) != files:
        raise ValueError('PRIVATE_ATTACHMENT_ROOT must match the native Attachments directory.')
    mail = state / 'Configuration/mail-settings.json'
    recipient = state / 'Recovery/backup-recipient.txt'
    for path in (mail, recipient):
        if path.resolve() != path or path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f'Invalid native storage file: {path}')
    return StorageLayout(state, files, mail, state / 'Logs', state / 'Backups', recipient)


def storage_paths(project):
    """Return the runtime state and private attachment directories."""
    layout = storage_layout(project)
    return layout.state, layout.files
