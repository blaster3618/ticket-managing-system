"""Create per-installation credentials once; refresh only allowed host addresses."""

import hashlib
import os
from pathlib import Path
import re
import secrets
import subprocess


def setup(root, hosts):
    if not hosts or any(not re.fullmatch(r'[A-Za-z0-9.-]+', host) for host in hosts.split(',')):
        raise ValueError('Use comma-separated IPv4 addresses or hostnames, without URLs or ports.')
    root.mkdir(parents=True, exist_ok=True)
    os.umask(0o077)
    config = root / 'portal.env'
    if not config.exists():
        password = secrets.token_hex(32)
        code = secrets.token_urlsafe(18)
        with (root / 'first-admin.txt').open('x', encoding='utf-8') as host_file:
            host_file.write(code + '\n')
        config.write_text(
            f'POSTGRES_USER=portal\nPOSTGRES_DB=support_portal\nPOSTGRES_PASSWORD={password}\n'
            f'PGUSER=portal\nPGDATABASE=support_portal\nPGPASSWORD={password}\n'
            f'DJANGO_SECRET_KEY={secrets.token_hex(48)}\n'
            f'PORTAL_FIRST_ADMIN_SHA256={hashlib.sha256(code.encode()).hexdigest()}\n'
            'PORTAL_BASE_URL=http://127.0.0.1:8080\n',
            encoding='utf-8',
        )
    lines = [
        line for line in config.read_text(encoding='utf-8').splitlines() if not line.startswith('DJANGO_ALLOWED_HOSTS=')
    ]
    temporary = config.with_suffix('.tmp')
    temporary.write_text('\n'.join(lines) + f'\nDJANGO_ALLOWED_HOSTS={hosts}\n', encoding='utf-8')
    temporary.replace(config)
    identity = root / 'backup-identity.txt'
    recipient = root / 'backup-recipient.txt'
    if not identity.exists():
        if recipient.exists():
            raise ValueError(
                'Backup identity is missing. Restore it before setup; the encryption key will not be replaced.'
            )
        subprocess.run(['age-keygen', '-o', str(identity)], check=True, capture_output=True)
    public = subprocess.run(['age-keygen', '-y', str(identity)], check=True, capture_output=True, text=True).stdout
    recipient.write_text(public, encoding='utf-8')
    print('Portable configuration ready. Keep a separate, secure copy of the Docker backup-identity.txt file.')


if __name__ == '__main__':
    setup(Path('/state'), os.environ.get('PORTAL_HOSTS', 'localhost,127.0.0.1'))
