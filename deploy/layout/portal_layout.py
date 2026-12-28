"""Manage a private, version-neutral portal administration directory. Python 3.12+."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4

VERSION = 1
SCRIPT = 'portal.py'
INDEX = 'layout.json'
SLOTS = ('current', 'previous')
LINKS = {
    'current': 'releases/current',
    'previous': 'releases/previous',
    'current-runtime': 'runtime/current',
    'previous-runtime': 'runtime/previous',
    **{key: key for key in ('config', 'data', 'logs', 'static', 'backups')},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def regular(path, directory=False):
    """Reject redirection in installation paths. Runtime interpreters may be symlinks."""
    st = path.lstat()
    test = stat.S_ISDIR if directory else stat.S_ISREG
    require(test(st.st_mode) and path.resolve(strict=True) == path, f'Unexpected path: {path}')
    require(not getattr(st, 'st_file_attributes', 0) & 1024, f'Reparse point: {path}')
    return path


def read_json(path):
    def unique(items):
        obj = dict(items)
        require(len(items) == len(obj), 'Duplicate deployment field')
        return obj

    return json.loads(regular(path).read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def commit(value):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value), 'Expected a full release commit')
    return value


def verify_source(root, folder, windows):
    name = folder.name
    require(folder == root / 'releases' / name, 'Release outside release directory')
    regular(folder, True)
    if windows:
        record = read_json(root / 'ops' / f'release-{commit(name)}.json')
        expected = record['sha256']
    else:
        require(re.fullmatch('[0-9a-f]{7,40}', name), 'Invalid release directory')
        record = read_json(root / 'backups' / f'pre-{name}' / 'release.json')
        expected = record['files']
    sha = commit(record['commit'])
    require(sha.startswith(name), 'Release receipt mismatch')
    require(isinstance(expected, dict) and 'manage.py' in expected, 'Invalid source inventory')

    def fail(exc):
        raise exc

    seen = set()
    for path, dirs, files in os.walk(folder, onerror=fail):
        parent = Path(path)
        for child in dirs:
            regular(parent / child, True)
        if windows and parent == folder and '.venv' in dirs:
            dirs.remove('.venv')
        for child in files:
            file = regular(parent / child)
            key = file.relative_to(folder).as_posix()
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            require(key in expected and expected[key].lower() == digest, f'Unverified release file: {key}')
            seen.add(key)
    require(seen == set(expected), 'Missing release files')
    return sha


def reference(path, pattern):
    # Inspect launchers as text. Never source the environment or print its content.
    values = set(re.findall(pattern, regular(path).read_text(encoding='utf-8')))
    require(len(values) == 1, f'Expected one reference in {path.name}')
    return values.pop()


def hosted_paths(root):
    """Grouped hosts keep environment files out of the launchers and the writable mail settings."""
    if os.path.lexists(root / 'config/portal.env') or os.path.lexists(root / 'ops/run-web.sh'):
        return regular(root / 'ops', True), regular(root / 'config', True), regular(root / 'state/logs', True)
    return root, root, root / 'state'


def linux_pair(root, previous, installed):
    ops, env, _ = hosted_paths(root)
    refs = set()
    for name in ('portal.env', 'run-web.sh', 'run-mail.sh', 'manage-release.sh', 'start-mail.py'):
        refs.add(reference((env if name == 'portal.env' else ops) / name, r'\breleases/([a-f0-9]{7,40})\b'))
    refs.add(reference(ops / 'deployment_settings.py', r'\bpublic-static/([a-f0-9]{7,40})\b'))
    require(len(refs) == 1, 'Linux launchers and static deployment disagree')
    live = refs.pop()
    if previous is None:
        require(installed, 'Specify --previous with the full rollback commit')
        ids = installed['commits']
        previous = ids['previous'] if ids['current'].startswith(live) else ids['current']
    previous = commit(previous)
    matches = [p for p in (root / 'releases').iterdir() if len(p.name) >= 7 and previous.startswith(p.name)]
    require(len(matches) == 1, 'Missing or ambiguous rollback release')
    runtimes = {reference(ops / name, r'\b(venv-[\w.-]+)/bin/python\b') for name in ('run-web.sh', 'run-mail.sh')}
    require(len(runtimes) == 1, 'Linux runtime paths disagree')
    runtime = root / runtimes.pop()
    require((runtime / 'bin/python').is_file(), 'Missing Linux interpreter')
    return (root / 'releases' / live, matches[0]), runtime, previous


def discover(root, profile, previous=None, installed=None):
    regular(root, True)
    regular(root / 'releases', True)
    win = profile == 'windows'
    require(win or profile == 'linux', 'Unknown profile')
    if win:
        require(previous is None, 'Windows reads Previous from deployment.json')
        state = read_json(root / 'config/deployment.json')
        pair = tuple(Path(state[key]) for key in ('Active', 'Previous'))
        data = root / 'data'
        require(Path(state['State']) == data, 'Unexpected state directory')
        static = root / 'proxy/staticfiles'
        if not os.path.lexists(static):
            static = data / 'staticfiles'
        targets = dict(config=root / 'config', logs=data / 'logs', backups=data / 'backups', static=static)
        settings = root / 'config/production.env'
    else:
        pair, runtime, previous = linux_pair(root, previous, installed)
        data = root / 'state'
        ops, env, logs = hosted_paths(root)
        regular(data / 'config', True)
        targets = dict(
            config=data / 'config' if ops == root else env,
            logs=logs,
            backups=root / 'backups',
            static=root / 'public-static' / pair[0].name,
        )
        settings = env / 'portal.env'
    regular(settings)
    regular(data / 'attachments', True)
    targets['data'] = data
    commits = {}
    for role, folder in zip(SLOTS, pair, strict=True):
        commits[role] = verify_source(root, folder, win)
        targets[role] = folder
        if win:
            runtime = folder / '.venv'
            regular(runtime / 'Scripts/python.exe')
        targets[f'{role}-runtime'] = runtime
    require(commits['current'] != commits['previous'], 'Current and rollback releases must differ')
    if not win:
        require(commits['previous'] == previous, 'Wrong rollback receipt')
        require(
            (pair[0] / 'requirements.txt').read_bytes() == (pair[1] / 'requirements.txt').read_bytes(),
            'Shared Linux runtime needs matching release requirements. Review dependencies before switching.',
        )
        require(linux_pair(root, previous, installed) == (pair, runtime, previous), 'Linux launchers changed')
    else:
        require(read_json(root / 'config/deployment.json') == state, 'Windows deployment changed')
    paths = {key: str(regular(target, True)) for key, target in targets.items()}
    return dict(version=VERSION, root=str(root), profile=profile, commits=commits, paths=paths)


def private_home(path):
    regular(path, True)
    if os.name != 'nt':
        info = path.stat()
        require(info.st_uid == os.geteuid() and not info.st_mode & 0o077, 'Use a private, owner-only admin directory')


def link_matches(path, target):
    if not path.is_symlink():
        return False
    value = os.readlink(path)
    if os.name == 'nt':
        # Windows can return the NT substitute name for an absolute link.
        value = value.removeprefix('\\\\?\\')
    return Path(value) == target


def inspect_home(home):
    record = read_json(home / INDEX)
    require(record['version'] == VERSION and set(record['paths']) == set(LINKS), 'Unrecognized admin layout')
    require(regular(home / SCRIPT).stat().st_nlink == 1, 'Unexpected admin tool')
    require(hashlib.sha256((home / SCRIPT).read_bytes()).hexdigest() == record['tool'], 'Installed tool changed')
    allowed = {INDEX, SCRIPT}
    for directory in ('releases', 'runtime'):
        folder = regular(home / directory, True)
        require(set(os.listdir(folder)) == set(SLOTS), f'Foreign or missing entry in {directory}')
        allowed.add(directory)
    for key, name in LINKS.items():
        path = home / name
        require(link_matches(path, Path(record['paths'][key])), f'Unexpected link: {name}')
        allowed.add(name.split('/')[0])
    require(set(os.listdir(home)) == allowed, 'Foreign file in admin directory')
    return record


def write_new(path, content):
    with path.open('xb') as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def publish(home, old, new, source):
    """Write only our own names. On failure restore the prior pointers, never walk their targets."""
    data = json.dumps(new, indent=2, sort_keys=True).encode() + b'\n'
    touched = []
    created = []
    temporary = home / ('.pending-' + uuid4().hex)
    try:
        if old is None:
            for name in ('releases', 'runtime'):
                (home / name).mkdir(mode=0o700)
                created.append(home / name)
            write_new(home / SCRIPT, source)
            created.append(home / SCRIPT)
        for key, name in LINKS.items():
            dest = Path(new['paths'][key])
            before = Path(old['paths'][key]) if old else None
            if dest == before:
                continue
            path = home / name
            if before is not None:
                require(link_matches(path, before), 'Concurrent link change')
                path.unlink()
            touched.append((path, before, dest))
            path.symlink_to(dest, target_is_directory=True)
        write_new(temporary, data)
        os.replace(temporary, home / INDEX)
    except BaseException:
        temporary.unlink(missing_ok=True)
        for path, before, dest in reversed(touched):
            if link_matches(path, dest):
                path.unlink()
            if before is not None and not os.path.lexists(path):
                path.symlink_to(before, target_is_directory=True)
        for path in reversed(created):
            path.rmdir() if path.is_dir() else path.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(required=True, dest='action')
    install = subs.add_parser('install')
    install.add_argument('--home', type=Path, required=True)
    install.add_argument('--root', type=Path, required=True)
    install.add_argument('--profile', choices=['linux', 'windows'], required=True)
    install.add_argument('--previous')
    subs.add_parser('check')
    subs.add_parser('path').add_argument('key', choices=[*LINKS, 'settings', 'attachments'])
    subs.add_parser('refresh').add_argument('--previous')
    subs.add_parser('remove')
    args = parser.parse_args()
    installing = args.action == 'install'
    script = Path(__file__).absolute()
    home = args.home if installing else script.parent
    require(home.is_absolute(), 'Expected an absolute home path')
    private_home(home)
    if not installing:
        require(script.name == SCRIPT, 'Use the installed portal.py')
    old = None if installing and not os.listdir(home) else inspect_home(home)
    if args.action == 'remove':
        for name in LINKS.values():
            (home / name).unlink()
        for name in ('releases', 'runtime'):
            (home / name).rmdir()
        for name in (INDEX, SCRIPT):
            (home / name).unlink()
        print('Removed admin entries only. The private home is empty.')
        return
    root = args.root if installing else Path(old['root'])
    profile = args.profile if installing else old['profile']
    require(root.is_absolute() and not home.is_relative_to(root) and not root.is_relative_to(home), 'Overlapping roots')
    if old:
        require(old['root'] == str(root) and old['profile'] == profile, 'Different installation already registered')
    config = discover(root, profile, getattr(args, 'previous', None), old)
    source = regular(script).read_bytes()
    config['tool'] = hashlib.sha256(source).hexdigest()
    if args.action in ('install', 'refresh') and old != config:
        if old:
            require(old['tool'] == config['tool'], 'Remove the prior admin layout before upgrading its tool')
            require(inspect_home(home) == old, 'Concurrent layout change')
        publish(home, old, config, source)
    require(inspect_home(home) == config, 'Stale administration layout. Run refresh after a completed release change.')
    if args.action == 'path':
        paths = config['paths']
        paths['attachments'] = str(Path(paths['data']) / 'attachments')
        paths['settings'] = str(
            root / 'config/production.env' if profile == 'windows' else hosted_paths(root)[1] / 'portal.env'
        )
        print(paths[args.key])
    else:
        print('Verified release files and admin links')
        for key in SLOTS:
            print(key, config['commits'][key])


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        sys.exit(f'Layout check failed: {error}')
