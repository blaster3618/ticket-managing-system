"""Windows cross-version and coexistence cases, with no access to production installations."""

from end_to_end import *


def latest(root):
    return sorted(root.glob('setup-*.log'), key=lambda f: f.stat().st_mtime_ns)[-1]


def verified_backup(root, state, archive, baseline=None):
    assert state in (target(root)[1], target(root, True)[1])
    assert archive.resolve() == archive and archive.is_relative_to(state / 'Backups')
    assert archive.read_bytes().startswith(b'age-encryption.org/v1\n')
    age = D / 'work/payload/Runtime/Tools/age/age.exe'
    assert digest(age) == APPROVED['Runtime/Tools/age/age.exe']
    raw = sp.check_output(
        [age, '-d', '-i', state / 'Recovery/backup-identity.txt', archive],
        cwd=root,
        timeout=150,
        stdin=sp.DEVNULL,
        stderr=sp.DEVNULL,
        creationflags=FLAGS,
    )
    with tarfile.open(mode='r:', fileobj=io.BytesIO(raw)) as package:
        manifest = json.load(package.extractfile('manifest.json'))
        assert {member.name for member in package} == set(manifest['files']) | {'manifest.json'}
        for name, value in manifest['files'].items():
            assert hashlib.sha256(package.extractfile(name).read()).hexdigest() == value
        for path in (state / 'Attachments').iterdir():
            assert manifest['files']['attachments/' + path.name] == digest(path)
        assert package.extractfile('database.dump').read(5) == b'PGDMP'
        assert len(manifest['tables']) == 35
        if baseline:
            assert (
                hashlib.sha256(json.dumps(manifest['tables'], sort_keys=True).encode()).hexdigest()
                == baseline.read_text().strip()
            )


def old_import(root):
    app, state = target(root)
    imported, copy = target(root, True)
    assert digest(app / 'Manifest.json') == APPROVED['Manifest.json']
    assert not (state / 'Database/postmaster.pid').exists() and not (state / 'Configuration/first-admin.txt').exists()
    previous = inventory(state)
    rc, log = install(root, free(), '/IMPORT=' + str(app), '/TASKS=desktop', exe=C)
    assert rc == 0 and b'Native import verified.' in log.read_bytes()
    assert digest(imported / 'Manifest.json') == '5217188fc13848db7e3c2860db3340eb1778d85748f7b19952d24316b26a5cea'
    assert previous == inventory(state) and inventory(state / 'Attachments') == inventory(copy / 'Attachments')
    initial = json.loads((copy / 'import-check.json').read_bytes())
    assert initial['active_admins'] == 1 and initial['tables'] == 35 and initial['mail_paused']
    verified_backup(root, copy, copy / 'Backups/pre-import.age')
    ok(root, 'Created and verified a genuine v0.3.1 imported copy, leaving the standard installation unchanged')


def fingerprint(app):
    return (digest(app / 'Manifest.json'), digest(app / 'Application/.local/state-dir.txt'))


def maintain(root, action, imported, login=True):
    app, state = target(root, imported)
    other, otherstate = target(root, not imported)
    assert not any((s / 'Database/postmaster.pid').exists() for s in (state, otherstate))
    side = other.is_dir()
    assert side == otherstate.is_dir()
    if side:
        other_code = fingerprint(other)
        other_files = inventory(otherstate)
    if action == 'reconnect':
        assert not app.exists()
    else:
        previous = fingerprint(app)
    old = app.with_name(app.name + ' - Previous')
    files = inventory(state)
    links = inventory(root / 'Shell')
    target_name = 'imported' if imported else 'standard'
    args = ['/MAINTAIN=' + action, '/PORTAL=' + target_name, '/TASKS=desktop']
    rc, log = install(root, free(), *args)
    if rc:
        for line in log.read_bytes().splitlines():
            if b'Maintenance failed' in line:
                print(line[-200:].decode('utf8', 'replace'), flush=True)
    assert rc == 0 and b'Verified maintenance complete: ' + action.encode() in log.read_bytes()
    assert not app.with_name(app.name + ' - Maintenance').exists()
    assert not app.with_name(app.name + ' - Replaced').exists()
    if side:
        assert other_code == fingerprint(other) and other_files == inventory(otherstate)
    else:
        assert not other.exists() and not otherstate.exists()
    assert all(digest(root / 'Shell' / name) == v for name, v in links.items() if name.endswith(other.name + '.lnk'))
    after = inventory(state)
    assert files.items() <= after.items()
    (added,) = set(after) - set(files)
    assert added.startswith('Backups/maintenance/' + action + '-') and added.endswith('.age')
    baseline = root / ('imported-tables.sha256' if imported else 'fixture-tables.sha256')
    verified_backup(root, state, state / added, baseline if login else None)
    ok(
        root,
        f'{target_name} {action} preserved every existing state file and added exactly one verified encrypted backup',
    )
    if action == 'uninstall':
        assert not app.exists() and not old.exists()
        assert not any(p.name.endswith(app.name + '.lnk') for p in (root / 'Shell').rglob('*.lnk'))
        assert not (state / 'Database/postmaster.pid').exists()
        assert (state / 'Recovery/backup-identity.txt').is_file()
        ok(
            root,
            f'{target_name} uninstall removed the application and its shortcuts, preserved keys and '
            'independently recoverable files',
        )
    else:
        assert b'Post-switch startup and login verified.' in log.read_bytes()
        audit(root, imported, action == 'reconnect')
        if action == 'upgrade':
            assert previous == fingerprint(old)
            ok(
                root,
                f'{target_name} upgrade from {previous[0][:12]} passed installed web server and login '
                'checks and kept rollback files',
            )
        if login:
            verify(root, imported)
            ok(
                root,
                f'{target_name} {action} kept the administrator login, 35 table hashes, customer, '
                'attachment, paused mail and conversation',
            )


def damage_and_repair(root):
    app, state = target(root, True)
    assert digest(app / 'Manifest.json') == APPROVED['Manifest.json'] and app.resolve() == app
    damaged = app / 'Application/manage.py'
    assert digest(damaged) == APPROVED['Application/manage.py']
    damaged.write_bytes(b'# Test damage only\n')
    link = root / 'Shell/Programs' / (app.name + '.lnk')
    assert link.resolve() == link and not link.is_symlink()
    link.unlink()
    maintain(root, 'repair', True)
    (saved,) = app.parent.glob(app.name + ' - Replaced - Saved *')
    assert (saved / 'Application/manage.py').read_bytes() == b'# Test damage only\n'
    assert digest(damaged) == APPROVED['Application/manage.py'] and link.is_file()
    ok(root, 'Repaired altered imported code and its missing shortcut, kept the changed file for inspection')


def fresh_retry():
    root = new(EXE)
    app, data = target(root)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        code, log = install(root, listener.getsockname()[1])
        assert code and b'web port is unavailable' in log.read_bytes() and not app.exists() and not data.exists()
    ok(root, 'Occupied port refused before writing application or data')
    for args in (['/MAINTAIN=unknown'], ['/DIR=' + str(root / 'unexpected')], ['/MAINTAIN=repair', '/PORTAL=imported']):
        code, log = install(root, free(), *args)
        assert code and not app.exists() and not data.exists() and not (root / 'unexpected').exists()
    ok(root, 'Unknown maintenance action, destination override and nonexistent imported target refused')
    for where, stem in [('Desktop', PRODUCT), ('Startup', 'Start ' + PRODUCT), ('Programs', PRODUCT)]:
        link = root / 'Shell' / where / (stem + '.lnk')
        link.parent.mkdir(parents=True, exist_ok=True)
        sentinel = secrets.token_bytes(64)
        with link.open('xb') as f:
            f.write(sentinel)
        code, log = install(root, free(), '/TASKS=desktop,startup')
        assert code and b'A requested shortcut already exists' in log.read_bytes()
        assert link.read_bytes() == sentinel and not app.exists() and not data.exists()
        assert not list(app.parent.glob('*Incomplete*'))
        assert link.resolve() == link
        link.unlink()
        ok(root, 'Preserved conflicting ' + where + ' shortcut before extraction with no partial application or data')
    port = free()
    code, log = install(root, port, '/TASKS=desktop,startup')
    assert code == 0 and b'Fresh portal installation verified.' in log.read_bytes()
    assert int((data / 'Configuration/web-port.txt').read_text()) == port
    ok(root, 'Fresh setup retried in the same location after clearing shortcut collisions')
    clean_launch(root)
    return root


def rollback(root, after_switch=True):
    app, state = target(root)
    assert digest(app / 'Manifest.json') in (
        '537ce40c73103f36eb3ada1d378d7c19c8a5ee8b200828a1704052410296cd73',
        'ccd69450c0226c069710d7b517107f7dfa4968e2af793d98bfb9010b3d9cffef',
    )
    assert not (state / 'Database/postmaster.pid').exists()
    code = inventory(app)
    links = inventory(root / 'Shell')
    before = inventory(state)
    injection = '/TESTSTARTUPFAIL=1' if after_switch else '/TESTROLLBACK=1'
    rc, log = install(root, free(), '/MAINTAIN=upgrade', '/PORTAL=standard', '/TASKS=desktop', injection)
    details = log.read_bytes()
    if rc != 9 or b'Original application restored' not in details:
        for line in details.splitlines():
            if b'Maintenance failed' in line or b'Post-switch' in line:
                print(line[:200], flush=True)
    assert rc == 9 and b'Original application restored' in details
    if after_switch:
        assert b'Post-switch startup failed with code 55.' in details
    else:
        assert b'Maintenance failed with code 49.' in details
    assert not any(
        app.with_name(app.name + suffix).exists() for suffix in (' - Previous', ' - Maintenance', ' - Replaced')
    )
    assert inventory(app) == code and inventory(root / 'Shell') == links
    after = inventory(state)
    assert before.items() <= after.items()
    (extra,) = set(after) - set(before)
    assert extra.startswith('Backups/maintenance/upgrade-') and extra.endswith('.age')
    verified_backup(root, state, state / extra, root / 'fixture-tables.sha256')
    verify(root, False)
    event = 'Startup failure after switch' if after_switch else 'Mid-switch failure'
    ok(
        root,
        event + ' restored the exact old application and links, verified the backup, all data, 35 tables '
        'and original HTTP login',
    )


def retained(root, imported=True):
    app, state = target(root, imported)
    assert not app.exists() and state.is_dir()
    original = inventory(state)
    option = '/PORTAL=' + ('imported' if imported else 'standard')
    rc, log = install(root, free(), '/MAINTAIN=repair', option)
    assert rc and b'No supported installation' in log.read_bytes()
    args = ['/IMPORT=' + str(target(root)[0])] if imported else []
    rc, log = install(root, free(), *args)
    assert rc and b'data folder already exists' in log.read_bytes()
    assert inventory(state) == original and not app.exists()
    ok(root, 'Fresh setup and repair refused to overwrite retained data')
    maintain(root, 'reconnect', imported)
    before = inventory(state)
    rc, log = install(root, free(), '/MAINTAIN=reconnect', option)
    assert rc and b'An application is already present' in log.read_bytes() and inventory(state) == before
    ok(root, 'Repeat reconnect safely rejected for an existing application')


def guards(root):
    app, state = target(root)
    before = inventory(state)
    missed = target(root, True)[0]
    cases = [('/MAINTAIN=reconnect', '/PORTAL=imported'), ('/MAINTAIN=repair', '/PORTAL=wrong')]
    for args in cases:
        rc, log = install(root, free(), *args)
        assert rc and not missed.exists()
    stage = app.with_name(app.name + ' - Maintenance')
    stage.mkdir()
    rc, log = install(root, free(), '/MAINTAIN=upgrade')
    assert rc and b'previous maintenance operation' in log.read_bytes()
    assert stage.resolve() == stage
    stage.rmdir()
    assert inventory(state) == before
    ok(root, 'Rejected absent retained data, invalid portal and interrupted maintenance without changing state')


def repeat(primary, old):
    # Only one installer may run at a time. Each scenario uses an independent fixed trial tree.
    for root in (primary, old):
        target(root)
    guards(primary)
    rollback(primary)
    maintain(primary, 'upgrade', False)
    fresh = fresh_retry()
    migrate(old)
    maintain(old, 'upgrade', False)
    damage_and_repair(old)
    maintain(old, 'uninstall', True)
    retained(old, True)
    old_import(fresh)
    maintain(fresh, 'upgrade', True, False)
    maintain(primary, 'uninstall', False)
    retained(primary, False)
    return fresh
