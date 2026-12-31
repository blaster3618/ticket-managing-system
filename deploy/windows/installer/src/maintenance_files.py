"""Manage application slots only. Company storage is never moved or removed here."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

ROOT = Path(__file__).absolute().parents[1]
PRODUCT = 'Ticket Support System'
MARKER = 'Application/.local/state-dir.txt'
# Only Repair and Uninstall may replace earlier 1.0.0 drafts.
REPAIR_DRAFTS = (
    'aaa57890f754f0ef1043e1061873fe67272ee82e1f898a3c5b779495ee520889',
    '00a9197683634164e532179b947d343df03367adc9925ae2a109e28be4538588',
    'ae415b8d6a81e82e5e9e0ad6bfcba25a00b6db53742f14f4580e0e079ac63686',
)
PREVIEW_060 = 'f11d560ccfefe2a725f4a6e861bcef4653ad51ea18536c8b3a104631b1f3a8ad'
SIDEBAR_CSS = 'Application/static/company-photos.css'
ORIGINAL_CSS = 'bd5ef69615ade9e133483b1bbbf29185e00a944a49688f8fb32ea338d03dff6e'
REVIEWED_CSS = 'f0eb28d5057cbd39e29ec0d4899cad7dac9e6fd9b926e7e5e5c83d66c3d7719a'
OLD = {'ccd69450c0226c069710d7b517107f7dfa4968e2af793d98bfb9010b3d9cffef': '0.3.0-preview',
       '5217188fc13848db7e3c2860db3340eb1778d85748f7b19952d24316b26a5cea': '0.3.1-preview',
       '537ce40c73103f36eb3ada1d378d7c19c8a5ee8b200828a1704052410296cd73': '0.3.2-preview',
       'f162bce2381281f4d11c13ecb9e82170912fc503dbfc7c7263272d22b3afd8cc': '0.3.3-preview',
       '2d776f65dce0cff9c72abb1b17fab2a704a90c7b244ce0d268a11bd79cb078fe': '0.5.0-preview',
       PREVIEW_060: '0.6.0-preview',
       '46be3439ea11c3cfa7f735552e7925ea358c4369c8c61d23a615c9cc8ff87fe7': '0.7.0-preview',
       '96fec93f5d7d9f93a460f75c7f398576b5747259c4f027e226d4a167a18cbba2': '0.7.1-preview',
       '24b8472140c49fdab310a0503d051b65ac07b743cff807b00af18282befe3a3f': '0.7.2-preview'}


def require(test, code=41):
    if not test:
        sys.exit(code)


def plain(path, directory=False):
    info = path.lstat()
    require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    require(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)


def safe_folder(folder):
    require(folder.is_absolute() and folder.resolve(strict=True) == folder)
    for path in (folder, *folder.parents):
        plain(path, True)


def check_reconnection(app, state):
    # A retained folder can be renamed, but it cannot also serve the other portal.
    sibling = app.with_name(PRODUCT + ' - Imported' if app.name == PRODUCT else PRODUCT)
    require(state.name.casefold() != sibling.name.casefold(), 43)
    if not os.path.lexists(sibling):
        return
    marker = sibling / MARKER
    safe_folder(marker.parent)
    plain(marker)
    require(marker.stat().st_size < 4096, 43)
    lines = marker.read_text(encoding='utf-8-sig').splitlines()
    require(len(lines) == 1 and lines[0].strip() == lines[0], 43)
    other = Path(lines[0])
    require(other.is_absolute() and re.fullmatch(r'[a-zA-Z]:', other.drive), 43)
    other = other.resolve()
    require(not state.is_relative_to(other) and not other.is_relative_to(state), 43)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def inventory(folder, expected, state, linked=True):
    safe_folder(folder)
    manifest = folder / 'Manifest.json'
    plain(manifest)
    key = digest(manifest)
    require(key in expected, 42)
    meta = json.loads(manifest.read_bytes())
    require(meta['product'] == PRODUCT and meta['platform'] == 'Windows x64' and meta['version'] == expected[key], 42)
    members = dict(meta['file_sha256'])
    members['Manifest.json'] = key
    # The reviewed 0.6.0 sidebar hotfix is the only alternate file accepted.
    # Keep the original expectation for every other file and every other release.
    if key == PREVIEW_060 and members.get(SIDEBAR_CSS) == ORIGINAL_CSS:
        sidebar = folder / SIDEBAR_CSS
        try:
            safe_folder(sidebar.parent)
            plain(sidebar)
            if digest(sidebar) == REVIEWED_CSS:
                members[SIDEBAR_CSS] = REVIEWED_CSS
        except FileNotFoundError:
            pass  # Exact verification rejects missing files. Uninstall may retire an incomplete copy.
    if linked:
        marker = folder / MARKER
        safe_folder(marker.parent)
        plain(marker)
        require(marker.stat().st_size < 4096 and marker.read_text(encoding='utf-8-sig').strip() == str(state), 43)
        members[MARKER] = digest(marker)
    return members


def contents(folder):
    for entry in os.scandir(folder):
        info = entry.stat(follow_symlinks=False)
        require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        path = Path(entry.path)
        if stat.S_ISDIR(info.st_mode):
            yield from contents(path)
        else:
            plain(path)
            yield path


def verify(folder, hashes, exact):
    found = set()
    for path in contents(folder):
        name = path.relative_to(folder).as_posix()
        if exact:
            require(name in hashes and digest(path) == hashes[name], 44)
        found.add(name)
    if exact:
        require(found == hashes.keys(), 44)


def retire(folder, approved, state):
    # Remove only bytes proven to belong to this product. Never follow links or use wildcard deletion.
    hashes = inventory(folder, approved, state)
    members = list(contents(folder))
    saved = folder.with_name(folder.name + ' - Saved ' + secrets.token_hex(6))
    require(not os.path.lexists(saved))
    folder.rename(saved)
    safe_folder(saved)
    for old in members:
        name = old.relative_to(folder).as_posix()
        path = saved / name
        if name in hashes:
            plain(path)
            if digest(path) == hashes[name]:
                path.unlink()
    for base, _, _ in os.walk(saved, topdown=False):
        path = Path(base)
        plain(path, True)
        if not any(path.iterdir()):
            path.rmdir()
    return saved.exists()


def prune_rollbacks(app, previous, current, state):
    # The switch parks the older rollback in a timestamped slot. Earlier installers
    # left the same slots behind. Never match manual copies or repair leftovers.
    pattern = re.compile(re.escape(previous.name) + r' - Saved [0-9]{8}-[0-9]{6}')
    older = [folder for folder in app.parent.iterdir() if pattern.fullmatch(folder.name)]
    if not older:
        return
    if current is not None:
        verify(app, inventory(app, current, state), True)
        verify(previous, inventory(previous, OLD, state), True)
    else:
        # A successful uninstall retired both owned slots before reaching this point.
        require(not os.path.lexists(app) and not os.path.lexists(previous), 45)
    preserved = False
    for folder in older:
        try:
            # Leave the whole copy for inspection if any file is unexpected.
            verify(folder, inventory(folder, OLD, state), True)
            preserved |= retire(folder, OLD, state)
        except (OSError, SystemExit):
            preserved = True
    if preserved:
        sys.exit(46)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('phase', choices=('verify','finish','clear'))
    parser.add_argument('action', choices=('upgrade','repair','uninstall','reconnect','modify'))
    parser.add_argument('application', type=Path)
    parser.add_argument('state', type=Path)
    parser.add_argument('manifest')
    args = parser.parse_args()
    app, state = args.application, args.state
    require(sys.flags.isolated and sys.dont_write_bytecode and sys.platform == 'win32')
    require(app.name in (PRODUCT, PRODUCT+' - Imported'))
    require(state.is_absolute() and state.name and re.fullmatch(r'[a-zA-Z]:', state.drive))
    require(app.parent.name == 'Program Files' or app.parent == Path(os.environ['ProgramFiles']))
    require(not state.is_relative_to(app.parent) and not app.is_relative_to(state))
    safe_folder(app.parent)
    stage = app.with_name(app.name + ' - Maintenance')
    previous = app.with_name(app.name + ' - Previous')
    replaced = app.with_name(app.name + ' - Replaced')
    require(re.fullmatch('[a-f0-9]{64}', args.manifest))
    this = {args.manifest: '1.0.0'}
    repairable = dict.fromkeys(REPAIR_DRAFTS, '1.0.0') | this
    approved = {**OLD, **repairable}
    if args.phase == 'clear':
        require(ROOT == stage)
        linked = os.path.lexists(stage / MARKER)
        verify(stage, inventory(stage, this, state, linked), True)
        return
    safe_folder(state)
    if args.phase == 'verify':
        require(ROOT == stage)
        try:
            verify(stage, inventory(stage, this, state, False), True)
        except (SystemExit, Exception):
            sys.exit(53)
        if args.action == 'reconnect':
            require(not os.path.lexists(app) and not os.path.lexists(previous), 45)
            check_reconnection(app, state)
        else:
            allowed = {'upgrade': OLD, 'repair': repairable, 'modify': this, 'uninstall': approved}[args.action]
            verify(app, inventory(app, allowed, state), args.action in ('upgrade','modify'))
        require(not os.path.lexists(replaced), 45)
        if os.path.lexists(previous):
            verify(previous, inventory(previous, OLD, state), False)
        if args.action != 'uninstall':
            marker = stage / MARKER
            marker.parent.mkdir()
            with marker.open('x', encoding='utf8') as f:
                f.write(str(state))
        return
    require(ROOT == (stage if args.action == 'uninstall' else app))
    require(digest(ROOT/'Manifest.json') == args.manifest)
    if args.action == 'upgrade':
        prune_rollbacks(app, previous, this, state)
        return
    if args.action == 'reconnect':
        return
    saved = retire(replaced, approved, state)
    if args.action == 'uninstall':
        if os.path.lexists(previous):
            saved |= retire(previous, OLD, state)
        prune_rollbacks(app, previous, None, state)
    if saved:
        sys.exit(46)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit(47)
