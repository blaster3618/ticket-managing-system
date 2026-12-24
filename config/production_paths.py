"""Keep production Django and the standalone backup tools on the same storage."""

import os
from pathlib import Path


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


def storage_paths(project):
    """Return the runtime state and private attachment directories."""
    project = Path(project).resolve()
    uploads = os.environ.get('PRIVATE_ATTACHMENT_ROOT')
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
