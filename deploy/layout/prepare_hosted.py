"""Prepare a grouped hosted-Linux launcher tree without modifying the running installation."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

ENV_FILES = ('db.env', 'portal.env', 'route.env')
SCRIPTS = ('start-services.sh', 'start-postgres.sh', 'manage-release.sh', 'run-web.sh', 'run-mail.sh')
MODULES = ('serve.py', 'deployment_settings.py', 'start-web.py', 'start-mail.py')
ENTRY_POINTS = ('start-services.sh', 'manage-release.sh')


def read(path, *, newline=None):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve(strict=True) != path:
        raise ValueError(f'Unexpected source file {path.name}')
    with path.open(encoding='utf-8', newline=newline) as source:
        return source.read()


def replace(text, old, new):
    if old not in text:
        raise ValueError('Unknown launcher format. Inspect the private files before changing paths.')
    return text.replace(old, new)


def save(path, text, mode):
    with path.open('x', encoding='utf-8', newline='\n') as output:
        output.write(text)
    path.chmod(mode)
    if path.suffix == '.py':
        compile(text, path.name, 'exec')
    if path.suffix == '.sh':
        subprocess.run(['/bin/sh', '-n', path], check=True, capture_output=True)


def mail_hook(admin, digest):
    # Only an explicit successful start signals a new release. Never run on a heartbeat or supervisor retry.
    return f'''
if __name__ == "__main__" and len(sys.argv) == 1:
    import hashlib
    tool = Path({str(admin / 'portal.py')!r})
    if tool.resolve(strict=True) != tool or hashlib.sha256(tool.read_bytes()).hexdigest() != {digest!r}:
        raise SystemExit("Check the installed administration tool before continuing.")
    subprocess.run([PYTHON, "-I", "-B", "-S", str(tool), "refresh"], check=True, timeout=60)
'''


def prepare(root, admin, stage, proxy_module):
    if os.name != 'posix' or not re.fullmatch(r'[A-Za-z_]\w*\.py', proxy_module):
        raise ValueError('Use a Linux host and the local HTTPS module filename')
    for path in (root, admin, stage.parent):
        if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_dir():
            raise ValueError('Supply canonical absolute directories')
    if not re.fullmatch(r'/[\w./-]+', str(root)) or admin.is_relative_to(root) or root.is_relative_to(admin):
        raise ValueError('Use a shell-safe installation path and a separate admin folder')
    if stage.parent != root / 'staging' or stage.name in ('', '.', '..') or os.path.lexists(stage):
        raise ValueError('Choose a new work directory directly under staging')
    if any(os.path.lexists(root / name) for name in ('config', 'ops', 'state/logs')):
        raise ValueError('Existing operational folders require manual review')
    if (stage.parent.stat().st_mode | admin.stat().st_mode) & 0o077:
        raise ValueError('Require private staging and administration directories')
    source = Path(__file__).with_name('portal_layout.py').resolve()
    # The installer copies the exact bytes, including line endings from a Windows checkout.
    tool = read(source, newline='')
    digest = hashlib.sha256(tool.encode()).hexdigest()
    names = (*ENV_FILES, *SCRIPTS, *MODULES, proxy_module, 'cloudflare-networks.txt')
    inputs = {name: read(root / name) for name in names}
    if len(names) != len(inputs):
        raise ValueError('Conflicting module name')
    stage.mkdir(mode=0o700)
    config = stage / 'config'
    ops = stage / 'ops'
    config.mkdir(mode=0o700)
    ops.mkdir(mode=0o755)
    save(stage / 'portal.py', tool, 0o600)
    for name in ENV_FILES:
        text = inputs[name]
        if name == 'portal.env':
            text = replace(text, f'PYTHONPATH={root}:{root}/releases/', f'PYTHONPATH={root}/ops:{root}/releases/')
        save(config / name, text, 0o600)
    for name in SCRIPTS:
        text = inputs[name]
        for item in ENV_FILES:
            text = text.replace(f'{root}/{item}', f'{root}/config/{item}')
        if name != 'start-postgres.sh':
            for item in (*SCRIPTS, *MODULES):
                text = text.replace(f'{root}/{item}', f'{root}/ops/{item}')
            if f'{root}/config/portal.env' not in text:
                raise ValueError(f'Check environment references in {name}')
        save(ops / name, text, 0o750)
    for name in ENTRY_POINTS:
        save(stage / name, f'#!/bin/sh\nset -eu\nexec {root}/ops/{name} "$@"\n', 0o750)
    for name in (*MODULES, proxy_module):
        text = inputs[name]
        if name == proxy_module:
            text = replace(text, f'{root}/cloudflare-networks.txt', f'{root}/ops/cloudflare-networks.txt')
        if name in ('start-web.py', 'start-mail.py'):
            web = name == 'start-web.py'
            for item in ('serve.py', 'run-web.sh') if web else ('run-mail.sh', 'manage-release.sh'):
                text = replace(text, f'BASE / "{item}"', f'BASE / "ops" / "{item}"')
            for log in ('portal.log',) if web else ('mail-supervisor.log', 'mail-worker.log'):
                text = replace(text, f'STATE / "{log}"', f'STATE / "logs" / "{log}"')
                text = text.replace('state/' + log, 'state/logs/' + log)
            if not web:
                if 'if __name__ == "__main__":' not in text or 'main(sys.argv[1]' not in text:
                    raise ValueError('Check mail launcher entry point')
                text += mail_hook(admin, digest)
        save(ops / name, text, 0o600 if name.startswith('start-') else 0o644)
    save(ops / 'cloudflare-networks.txt', inputs['cloudflare-networks.txt'], 0o644)
    ops.chmod(0o755)
    print('Prepared launchers and private configuration. No active paths changed.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('root', 'admin', 'stage'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--proxy-module', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        prepare(args.root, args.admin, args.stage, args.proxy_module)
    except (ValueError, OSError, subprocess.SubprocessError, SyntaxError) as error:
        sys.exit(f'Preparation stopped. Check the private launcher format and permissions ({type(error).__name__}).')
