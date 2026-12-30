"""Exercise the exact previously released EXE under its disposable Windows test root only."""

from base import *
import fixture
import io, tarfile
from datetime import datetime, timezone

APPROVED = json.loads((D / 'work/approved.json').read_bytes())
assert (
    digest(D / 'work/payload/Manifest.json')
    == APPROVED['Manifest.json']
    == 'f162bce2381281f4d11c13ecb9e82170912fc503dbfc7c7263272d22b3afd8cc'
)
assert (
    len(APPROVED) == 7617 and digest(EXE) == SHA == '46cba337cfd0d0c33635fc41609a1931fffe0d15ba5e391dc1c5116eea321662'
)


def ok(root, label):
    print('PASS', label, flush=True)
    with (root / 'results.jsonl').open('a', encoding='utf8') as out:
        out.write(json.dumps({'sha256': SHA, 'utc': datetime.now(timezone.utc).isoformat(), 'check': label}) + '\n')


def target(root, imported=False):
    if not __debug__:
        raise RuntimeError('Enable assertions')
    assert re.fullmatch('TSS-Trial-[a-f0-9]{12}', root.name) and root.parent == WORK
    exercise.checked_path(root)
    name = PRODUCT + (' - Imported' if imported else '')
    return root / 'Program Files' / name, root / 'ProgramData' / name


def inventory(base):
    results = {}
    assert base.resolve(strict=True) == base
    for folder, dirs, files in os.walk(base):
        for name in dirs:
            assert not (Path(folder) / name).lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        for name in files:
            f = Path(folder) / name
            results[f.relative_to(base).as_posix()] = digest(f)
    return results


def audit(root, imported=False, reconnected=False):
    app, state = target(root, imported)
    assert digest(root / EXE.name) == SHA
    marker = app / 'Application/.local/state-dir.txt'
    assert Path(marker.read_text(encoding='utf-8-sig')) == state
    actual = inventory(app)
    del actual['Application/.local/state-dir.txt']
    assert actual == APPROVED
    assert not (state / 'Database/postmaster.pid').exists()
    assert (state / 'Database/PG_VERSION').read_text().strip() == '17'
    assert all((root / 'Shell' / d / (app.name + '.lnk')).is_file() for d in ('Desktop', 'Programs'))
    assert (root / 'Shell/Startup' / ('Start ' + app.name + '.lnk')).exists() == (not imported and not reconnected)
    assert not (state / 'Configuration/lan-enabled.txt').exists()
    ok(
        root,
        ('Imported' if imported else 'Standard')
        + ' installation matched the full 7,617-file inventory. State is separate and shortcuts match',
    )


def clean_launch(root):
    app, state = target(root)
    assert not list((state / 'Attachments').iterdir()) and not list((state / 'Configuration').glob('mail*'))
    assert not (state / 'Docker').exists()
    audit(root)
    exercise.main(root)
    assert not (state / 'Configuration/first-admin.txt').exists()
    assert not (state / 'Database/postmaster.pid').exists()
    ok(
        root,
        'Fresh v0.3.3 tested first administrator claim, one-time code removal, sign-in, CSS and background launcher',
    )
    ok(root, 'Encrypted weekly backup and recovery matched 35 database tables and a synthetic attachment')


def credentials(root, imported=False):
    _, state = target(root, imported)
    dev = (state / 'Configuration/dev-env.ps1').read_bytes()
    identity = (state / 'Recovery/backup-identity.txt').read_bytes().splitlines()
    values = [next(line for line in identity if line.startswith(b'AGE-SECRET-KEY-1'))]
    for key in (b'PGPASSWORD', b'DJANGO_SECRET_KEY'):
        values.append(re.search(rb"\$env:" + key + rb" = '([^']+)'", dev)[1])
    return values


def seed(root):
    app, state = target(root)
    assert (
        digest(root / OLD.name) == OLD_SHA
        and digest(app / 'Manifest.json') == 'ccd69450c0226c069710d7b517107f7dfa4968e2af793d98bfb9010b3d9cffef'
    )
    password = fixture.seed(root)
    with (state / 'Docker/trial-only').open('x') as f:
        f.write(password)
    ok(
        root,
        'Genuine v0.3.0 baseline with synthetic customer, administrator, group, ticket, message, '
        'attachment, mail and Docker sentinel',
    )


def verify(root, imported):
    _, state = target(root)
    fixture.verify(root, (state / 'Docker/trial-only').read_text(), imported=imported)


def migrate(root):
    app, state = target(root)
    new, copy = target(root, True)
    source = inventory(state)
    links = inventory(root / 'Shell')
    rc, log = install(root, free(), '/IMPORT=' + str(app), '/TASKS=desktop')
    if rc:
        for f in (root / 'ProgramData').glob('TSS-New-*/setup.log'):
            print(f.read_text('utf-8-sig')[-390:], flush=True)
    assert rc == 0 and b'Native import verified.' in log.read_bytes()
    audit(root, True)
    assert source == inventory(state)
    assert all(digest(root / 'Shell' / p) == v for p, v in links.items())
    assert inventory(state / 'Attachments') == inventory(copy / 'Attachments')
    assert inventory(state / 'Backups') == inventory(copy / 'Backups/history')
    assert inventory(state / 'Recovery') == inventory(copy / 'Recovery')
    assert not (copy / 'Docker').exists() and not (copy / 'Configuration/first-admin.txt').exists()
    info = json.loads((copy / 'import-check.json').read_bytes())
    assert (
        info['tables'] == 35
        and info['accounts'] == 2
        and info['tickets'] == info['messages'] == info['attachments'] == 1
    )
    assert info['sequences'] == 32 and info['active_admins'] == 1 and info['mail_paused']
    assert digest(copy / 'Backups/pre-import.age') == info['backup_sha256']
    old, other = credentials(root), credentials(root, True)
    assert old[0] == other[0] and old[1] != other[1] and old[2] == other[2]
    shutil.copyfile(root / 'fixture-tables.sha256', root / 'imported-tables.sha256')
    ok(
        root,
        'v0.3.3 copied a v0.3.0 native portal, verified 35 tables and 32 sequences, preserved '
        'source bytes and historical backups, rotated the database password and excluded Docker',
    )
    verify(root, True)
    ok(root, 'Imported sign-in with original administrator, ticket and attachment matched and email stayed paused')
