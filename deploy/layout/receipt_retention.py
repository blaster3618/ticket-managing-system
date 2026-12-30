"""Stage and run the post-health hook on hosted Linux with a single config/release.json."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile
import json

if __package__:
    from . import retention as rules
else:
    # Isolated Python excludes the script directory. Import only from the protected helper directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import retention as rules

    sys.path.pop(0)


def check_processes(root, folder):
    for name in ('portal', 'mail-worker'):
        pid = rules.checked(root / 'state' / (name + '.pid')).read_text().strip()
        rules.require(re.fullmatch('[1-9][0-9]*', pid), 'Invalid PID')
        proc = Path('/proc') / pid
        env = (proc / 'environ').read_bytes().split(b'\0')
        paths = [os.fsdecode(e[11:]).split(':') for e in env if e.startswith(b'PYTHONPATH=')]
        rules.require(len(paths) == 1 and str(folder) in paths[0], 'Different process release')
        script = root / 'ops/serve.py' if name == 'portal' else folder / 'manage.py'
        rules.require(os.fsencode(script) in (proc / 'cmdline').read_bytes().split(b'\0'), 'Wrong process')


def verify(root, receipt):
    ref = rules.commit(receipt['commit'])
    folder = rules.checked(root / 'releases', True) / ref[:7]
    source, _ = rules.inventory(folder)
    rules.require('manage.py' in source and source == receipt['files'], 'Unverified release')
    return folder


def active(root):
    rules.checked(root, True)
    for directory in ('ops', 'state', 'config'):
        rules.checked(root / directory, True)
    receipt = rules.record(root / 'config/release.json')
    folder = verify(root, receipt)
    launchers = ('config/portal.env', 'ops/manage-release.sh', 'ops/run-web.sh', 'ops/run-mail.sh', 'ops/start-mail.py')
    for name in launchers:
        text = rules.checked(root / name).read_text()
        refs = set(re.findall(r'\breleases/([a-f0-9]{7,40})\b', text))
        rules.require(refs == {folder.name}, 'Launchers disagree')
    check_processes(root, folder)
    return receipt


def save(path, pair):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False) as temp:
        json.dump(pair, temp)
        temp.flush()
        os.fsync(temp.fileno())
    os.replace(temp.name, path)


def finish(root, action, before, after):
    """Run under the startup lock, only after the migration, web and worker checks passed."""
    private = rules.checked(root / 'ops/retention-v1', True)
    rules.require(not private.stat().st_mode & 0o077, 'Expected private state')
    path = private / 'slots.json'
    slots = rules.record(path)
    previous, displaced = slots['current'], slots['previous']
    live = active(root)
    rules.require(live['commit'] == rules.commit(after), 'Unexpected new release')
    rules.require(previous['commit'] == rules.commit(before) and before[:7] != after[:7], 'Stale switch')
    verify(root, previous)
    if action == 'rollback':
        rules.require(displaced == live, 'Unknown rollback')
    else:
        rules.require(action == 'update', 'Unknown action')
        if displaced:
            old = rules.commit(displaced['commit'])
            rules.require(old[:7] not in (before[:7], after[:7]), 'Ambiguous switch')
    pair = {'current': live, 'previous': previous}
    # Publish the new pair before cleanup. A failed retirement must never undo a successful update.
    save(path, pair)
    if action == 'rollback' or displaced is None:
        return 'Recorded both releases'

    def check():
        rules.require(rules.record(path) == pair and active(root) == live, 'Changed deployment')
        verify(root, previous)

    source = verify(root, displaced)
    rules.linux_references(root, (source,))
    rules.detach({source: (displaced['files'], {})}, private, check)
    return 'Retired ' + source.name


def stage(root, output):
    """Prepare a private candidate beside the launcher. Do not install it or start any service."""
    rules.require(output.parent == root / 'ops' and not output.exists(), 'Choose a new directory under ops')
    rules.require(re.fullmatch(r'/[a-zA-Z0-9_./-]+', str(root)), 'Unsupported launcher path')
    live = active(root)
    rules.require(list((root / 'releases').iterdir()) == [root / 'releases' / live['commit'][:7]], 'Need one release')
    launcher = rules.checked(root / 'ops/start-services.sh').read_text()
    prefix, _, last = launcher.rstrip().rpartition('\n')
    expected = ['set -eu', f'cd {root}', 'exec 8>state/start-web.lock', 'flock 8']
    for line in expected:
        rules.require(prefix.splitlines().count(line) == 1, 'Review startup lock')
    rules.require(f'{root}/ops/manage-release.sh migrate --check' in prefix, 'Review database check')
    rules.require(prefix.endswith(f' {root}/ops/start-web.py'), 'Review web check')
    pattern = rf'exec {re.escape(str(root))}/venv-[\w.-]+/bin/python {re.escape(str(root))}/ops/start-mail.py'
    rules.require(re.fullmatch(pattern, last), 'Review worker check')
    output.mkdir(mode=0o700)
    private = output / 'retention-v1'
    private.mkdir(mode=0o700)
    save(private / 'slots.json', {'current': live, 'previous': None})
    pins = []
    for source in (Path(__file__), Path(rules.__file__)):
        data = rules.checked(source.resolve()).read_bytes()
        (private / source.name).write_bytes(data)
        pins.append(f'{hashlib.sha256(data).hexdigest()}  ops/retention-v1/{source.name}')
    hook = f"""
case "${{1:-}}" in
    update|rollback)
        if /usr/bin/sha256sum --status -c - <<'PINS'
{chr(10).join(pins)}
PINS
        then
            /usr/bin/python3 -I -B -S ops/retention-v1/receipt_retention.py finish "$@" ||
                echo 'Startup passed. Review release retention.' >&2
        else
            echo 'Startup passed. Review changed retention tools.' >&2
        fi ;;
esac
"""
    staged = output / 'start-services.sh'
    staged.write_text(prefix + '\n' + last.removeprefix('exec ') + hook)
    staged.chmod(0o700)


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    setup = commands.add_parser('stage')
    setup.add_argument('--root', type=Path, required=True)
    setup.add_argument('--stage', type=Path, required=True)
    run = commands.add_parser('finish')
    run.add_argument('action', choices=('update', 'rollback'))
    run.add_argument('before')
    run.add_argument('after')
    args = parser.parse_args()
    if args.command == 'stage':
        stage(args.root, args.stage)
    else:
        root = Path(__file__).resolve().parents[2]
        lock = rules.checked(root / 'state/start-web.lock')
        rules.require(os.path.samestat(os.fstat(8), lock.stat()), 'Expected startup lock')
        fcntl.flock(8, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(finish(root, args.action, args.before, args.after))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        sys.exit(f'Review release retention ({type(exc).__name__}).')
