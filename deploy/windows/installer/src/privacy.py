"""Offline installer audit. CI builds stay unapproved until separately qualified."""

from collections import Counter
from pathlib import Path, PurePosixPath
from source_brand import source_brand
import gzip, hashlib, json, os, re, stat, sys, zipfile

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from vendor_review import SSH_PARSER, credential_view, host_view

W = HERE / 'work'
PAYLOAD = W / 'payload'
Z = HERE / 'bundle/dist/TicketSupport-Phase3A-67136a9-win-x64.zip'
EXE = W / 'compiled/TicketSupportSetup-1.0.0-x64.exe'
REPORT = HERE / 'work/privacy.json'
ZIP_SHA = '3951248ada422c8020c100d7abc48d244bae0be94f6d5313cacdcb5c210284ff'
EXE_SHA = None  # No separately approved executable for this preview.
ISCC_SHA = '0a8757031b33777e4c9cbffee40f11a5062b36d25cbe144c1db73b6102b80ad7'
PREVIOUS_MANIFEST_SHA = 'ae415b8d6a81e82e5e9e0ad6bfcba25a00b6db53742f14f4580e0e079ac63686'
COMMIT = '67136a9a4040c064ea027316e213abb54fa7bdfe'
# Reviewed changes to the initial admin flow, installed launcher and cooperative shutdown.
CHANGES = {
    'Application/scripts/local_runtime.py': 'd8ab8958255cd6d8d54d172a3497b30a895cdad601af24a65f25223592847bb6',
    'Application/accounts/first_admin.py': 'f49ebafff14d20fe5246fe800cc5a8444cf44f5852831fe471bc7b6c6c301aa2',
    'Launchers/start-local.ps1': '435c3b1701225116914f621fe8216800db37e2b4de291dda2dffa706c369b631',
}
ADDITIONS = {
    'Launchers/basic-user.ps1': '8648e629ca40c0468c7a7a6731dcda4d4411b97ee5937b9eecef99c84f9ebbdd',
    'Launchers/boot-process.ps1': '59ded38603c2d74ddf3078d7222387a33026847b46ba5b57007790347d644a76',
    'Launchers/installed-access.ps1': '73abdf18cee2ea2fffdf2abcfda9e509636833312e0bc7fbdec44573d8b457cc',
    'Launchers/uninstall.ps1': 'd8f15e405d915ae2760584111fa8246cc73f95d25833fba3345e9f573c526e25',
    'Launchers/configure.ps1': '9e0df19746c8db1833da39059b21daaa179a389eb329afae28756740e450a6c9',
    'Launchers/import_database.py': '4c2e57475d3ff4f71a89e1aefd9fb9dc4134ef06c502bb3246965928f4011648',
    'Launchers/import_portal.py': '253ce9c30d204ba3de8bd8e19647fb3c0fb2d7712160048faadcf0977e5b273e',
    'Launchers/maintenance_check.py': '4bb0735cc0afb69a041b5e4fff7df3fceb02d73e1d618a74cc8b3302197b929f',
    'Launchers/maintenance_files.py': 'd8a36ac10ebcd9a5b63178319882baae7d91f8eb2c3fe9362f53f35a601d3f13',
    'Launchers/maintenance_links.ps1': '9afcedf2fcf46d1190056a0c79c08f723b910c8a8be0cd23c5f25c828c7c5ee0',
    'Launchers/open.ps1': 'fdfc51beb48259e7faf6b106f271fde2d80cf594831ec0190267d6ad827104c6',
    'Launchers/provision.py': '28ca6ab71beebcfb42aa9ee93e5896f8110f5ed84675e9226de408b7bf9e6e28',
    'Runtime/Tools/age/keygen-licenses.txt': '8c39e7b91da0658dcc911f7d3bcd70bcfc079d687bed2d64fafda6b4190c2a8b',
    'Runtime/Tools/age/portal-keygen.exe': '42f4834081b79b377c47ea56794574c6f47555a2de524ee6d0263cd17a10fe9c',
}
INNO = {
    'boot-task.ps1': '97ce7a2c82702c8213cd5e3fe8e4592953f29e38b34459cc73163e79ef6ed740',
    'stop-portal.ps1': 'c169bd0043b1713962b2ed5fb0597767816547404f36c63a7de2de5fd5126562',
    'setup.iss': 'c81ff197159c37f8e1f4a036782c12cd383e4cf8daf56995fb5afc6a953aa76f',
    'maintenance.iss': 'a0bf726bd91ef795024530739a33bbfc070d7d3c5378ba2f181cabc874b2b419',
}
BLOCK_PATH = re.compile(r'''(?ix)(?:^|/)(?:\.git|\.ssh|\.aws|\.local|\.portable|\.venv|__pycache__|\.env[^/]*|
    backups?|pgdata|database|attachments|private-attachments|configuration|recovery|logs|fixtures?|tests?|docker|
    [a-f0-9]{32}|PG_VERSION|pg_control|postmaster\.pid|\.pgpass|[a-z0-9_-]+-env\.ps1|[a-z0-9_-]+\.lnk|
    (?:backup-(?:identity|recipient)|first-admin|web-port|state-dir|django-secret)\.txt|mail-settings\.json|
    portal-logo\.png|
    (?:credentials?|secrets?|accounts?|companies|customers?|tickets?|users?|contacts?|config)\.(?:ini|txt|json|csv|bak))
    (?:/|$)|\.(?:bak|dump|sqlite3?|db|sqlitedb|pst|ost|eml|mbox|kdbx|env|age|pem|key|pfx|p12|ppk|dat|crt|cer|
    jks|log|backup|rdp|csv|xls[xm]?|doc[xm]?|pptx|zip|7z|rar|tar|tgz|whl|pyc)$''')
SIGNATURES = {
    'keys': rb'AGE-SECRET-KEY-1[0-9A-Z]{58}|-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----|'
    rb'PuTTY-User-Key-File-\d:|-----BEGIN PGP PRIVATE KEY BLOCK-----|'
    rb'openssh-key-v1[\x04-\x20](?:none|aes[0-9]+-[a-z]+)',
    'service_tokens': rb'gh[pousr]_[0-9a-z]{36,}|github_pat_[a-z0-9_]{30,}|'
    rb'A(?:KIA|SIA)[A-Z0-9]{16}|AIza[0-9A-Za-z_-]{35}|xox[baprs]-[a-z0-9-]{15,}|'
    rb'sk-(?:proj-)?[a-z0-9_-]{32,}|sk_live_[0-9a-z]{22,}|'
    rb'eyJ[a-z0-9_-]{18,}\.eyJ[a-z0-9_-]{16,}\.[a-z0-9_-]{12,}',
    'live_credentials': rb'(?:postgres(?:ql)?|mysql|redis|mongodb|smtp|imap|https?)://[^:/\s@]{1,80}:[^\s/@]{3,100}@|'
    rb'authorization:\s*(?:basic|bearer)\s+[a-z0-9.+/=_-]{22,}|'
    rb'SCRAM-SHA-256\$\d+:[a-z0-9+/=]{12,}\$[a-z0-9+/=]{12,}',
    'database_or_backup': rb'age-encryption\.org/v1\r?\n-> (?:X25519|scrypt) [a-z0-9+/]{20,}|'
    rb'SQLite format 3\x00|-- PostgreSQL database dump\r?\n|'
    rb'COPY (?:public\.)?(?:accounts_user|tickets_ticket|tickets_message) \(.{1,1800}\) FROM stdin;',
}
SPECIFIC = {
    'personal_contact': rb'\b[a-z0-9_+.-]{1,64}@[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63}){1,5}\b|'
    rb'(?:tel:|\b(?:mobile|phone|whatsapp)\s*[:=]\s*)\+?\d[\d ()-]{7,18}\d',
    'personal_path': rb'[a-z]:[\\/]users[\\/]|/(?:home|Users)/[a-z0-9_.-]{2,}/|'
    rb'\\\\[a-z0-9_.-]{3,}\\(?:Users|Profiles|Backups|Documents)\\',
    'assigned_credentials': rb'''(?m)^\s*(?:\$env:)?["']?[a-z_0-9]*'''
    rb'''(?:secret_key|password|passwd|api_key|access_token|refresh_token|'''
    rb'''client_secret|oauth2_token|private_key|backup_identity)'''
    rb'''["']?\s*[:=]\s*["'][^"'\r\n]{3,}["']''',
    'static_mail_or_db': rb'''(?m)^\s*(?:\$env:)?["']?(?:mail_(?:smtp|imap|support_imap)_(?:user|host)|'''
    rb'''mail_from|pgpassword|smtp_password|smtp_username)'''
    rb'''["']?\s*[:=]\s*["'][^"'\r\n]+["']''',
    'customer_record': rb'''(?i)(?:INSERT\s+INTO\s+(?:public\.)?(?:accounts_(?:user|company)|'''
    rb'''tickets_(?:ticket|message|attachment))\s+[^;\r\n]*VALUES\s*\(\s*['"\d])|'''
    rb'''"(?:requester_name_at_submission|company_name_at_submission|'''
    rb'''storage_key|original_filename|customer_email)"\s*:\s*"[^"\r\n]{3,}"''',
}
BRAND = source_brand(COMMIT)
HOST = {
    s.lower().encode('utf8')
    for s in (BRAND, str(Path.home()), os.getenv('USERNAME', ''), os.getenv('COMPUTERNAME', ''))
    if len(s) > 5
}
CHECKS = {k: re.compile(v, re.I) for k, v in {**SIGNATURES, **SPECIFIC}.items()}
hits = Counter()
where = []
stage = 'input'


def require(value):
    if not value:
        raise ValueError('audit assertion')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
    return path.read_bytes()


def unique(items):
    require(len({k.casefold() for k, v in items}) == len(items))
    return dict(items)


def parse(data):
    return json.loads(data, object_pairs_hook=unique)


def name_ok(name):
    # Django's shipped test client is used by provision.py and maintenance_check.py.
    if name in {
        'Runtime/Python/Lib/site-packages/django/test/' + mod + '.py'
        for mod in ('__init__', 'client', 'html', 'runner', 'selenium', 'signals', 'testcases', 'utils')
    }:
        return True
    path = PurePosixPath(name)
    return (
        path.as_posix() == name
        and not path.is_absolute()
        and '..' not in path.parts
        and not BLOCK_PATH.search(name)
        and not any(char in name for char in '\\":;*?{}\n\r')
        and all(part == part.rstrip(' .') for part in path.parts)
        and (not name.lower().endswith('.sql') or name.startswith('Runtime/PostgreSQL/share/'))
    )


def scan(data, private, name=''):
    # Removing NULs also catches ASCII markers encoded as UTF-16LE/BE and UTF-32LE/BE.
    plain = data.replace(b'\x00', b'').lower()
    result = set()
    host_text = host_view(name, data, plain)
    if any(word in host_text for word in HOST):
        result.add('local_or_company_identifier')
    if b'SQLite format 3\x00' in data or data[:5] == b'PGDMP':
        result.add('database_or_backup')
    for category, pattern in CHECKS.items():
        if not private and category not in SIGNATURES:
            continue
        if category == 'keys' and not any(
            q in plain for q in (b'age-secret-key-', b'-----begin ', b'putty-user-key-file-', b'openssh-key-v1')
        ):
            continue
        if category == 'database_or_backup' and not any(
            q in plain for q in (b'age-encryption.org/v1', b'postgresql database dump', b'copy ')
        ):
            continue
        if category == 'live_credentials' and not any(
            q in plain for q in (b'://', b'authorization:', b'scram-sha-256$')
        ):
            continue
        if category == 'service_tokens' and not any(
            q in plain
            for q in (
                b'ghp_',
                b'gho_',
                b'ghu_',
                b'ghs_',
                b'ghr_',
                b'github_pat_',
                b'akia',
                b'asia',
                b'aiza',
                b'xox',
                b'sk-',
                b'sk_live_',
                b'eyj',
            )
        ):
            continue
        if pattern.search(plain):
            result.add(category)
    return result


# These findings refer to previously reviewed bytes pinned by the two source hashes or
# by the original ZIP. Changing even one byte independently fails the provenance checks.
REVIEWED = {
    'Vendor SSH parser delimiter': [('keys', SSH_PARSER)],
    'Windows API import declaration': [('personal_contact', 'setup.iss')],
    'Password-change field label': [('assigned_credentials', 'Application/accounts/activity_views.py')],
    'Vendor database tool format markers': [
        ('database_or_backup', n)
        for n in (
            'Runtime/PostgreSQL/bin/pg_dump.exe',
            'Runtime/PostgreSQL/bin/pg_restore.exe',
            'Runtime/Python/DLLs/sqlite3.dll',
        )
    ],
    'Vendor documentation URL in Tcl comment': [('live_credentials', 'Runtime/Python/tcl/tcl8/8.6/http-2.9.8.tm')],
    'Vendor embedded typeface or glyph labels': [
        ('service_tokens', n)
        for n in (
            'Runtime/Python/Lib/site-packages/PIL/ImageFont.py',
            'Runtime/Python/Lib/site-packages/pypdf/_codecs/adobe_glyphs.py',
        )
    ],
    'Vendor strings joined by the NUL-stripping scan': [
        ('service_tokens', n)
        for n in (
            'Runtime/PostgreSQL/bin/icudt67.dll',
            'Runtime/PostgreSQL/bin/libssl-3-x64.dll',
            'Runtime/PostgreSQL/bin/libzstd.dll',
            'Runtime/PostgreSQL/lib/dict_snowball.dll',
            'Runtime/Python/DLLs/libssl-3-x64.dll',
            'Runtime/Python/Lib/site-packages/cryptography/hazmat/bindings/_rust.pyd',
            'Runtime/Python/Lib/site-packages/django/conf/locale/fi/LC_MESSAGES/django.mo',
            'Runtime/Python/Lib/site-packages/django/conf/locale/sw/LC_MESSAGES/django.mo',
            'Runtime/Python/Lib/site-packages/psycopg_binary.libs/libssl-3-x64-7a52a2d16f04909443b674186e53f119.dll',
        )
    ],
}


def review(name, category, data):
    for reason, matches in REVIEWED.items():
        if (category, name) not in matches:
            continue
        if reason.startswith('Windows API'):
            require(
                CHECKS[category].findall(data) == [b'GetFileAttributesW@kernel32.dll', b'GetDriveTypeW@kernel32.dll']
            )
        elif reason.startswith('Password-change'):
            found = CHECKS[category].findall(data)
            require(len(found) == 1 and re.fullmatch(rb"\s*'must_change_password': '[a-zA-Z ]+'", found[0]))
        elif reason.startswith('Vendor database'):
            require(data[:2] == b'MZ' and name.startswith('Runtime/'))
        elif reason.startswith('Vendor documentation'):
            require(
                all(
                    line.strip().startswith(b'#') and b'www.bogus.net' in line
                    for line in data.splitlines()
                    if CHECKS[category].search(line)
                )
            )
        elif reason.startswith('Vendor SSH'):
            require(not CHECKS[category].search(credential_view(name, data)))
        elif reason.startswith('Vendor strings'):
            # Sliding a UTF-16 or UTF-32 decoding window through NUL-padded binary data must
            # not reveal a real token matching a NUL-joined string.
            for m in CHECKS[category].finditer(data.replace(b'\x00', b'')):
                value = m.group().decode('ascii')
                require(
                    not any(
                        value.encode(codec) in data
                        for codec in ('ascii', 'utf-16le', 'utf-16be', 'utf-32le', 'utf-32be')
                    )
                )
        elif reason.startswith('Vendor embedded'):
            if name.endswith('ImageFont.py'):
                require(
                    b'base64.b64decode' in data
                    and not re.search(rb'(?<![a-zA-Z0-9+/])AKIA[A-Z0-9]{16}(?![a-zA-Z0-9+/])', data)
                )
            else:
                require(not re.search(rb'A(?:KIA|SIA)[A-Z0-9]{16}', data))
        reviewed[reason] += 1
        return True
    return False


reviewed = Counter()


def check(name, data, private):
    for category in scan(data, private, name):
        if review(name, category, data):
            continue
        hits[category] += 1
        where.append((category, name))


def probe():
    for kind, specimen in {
        'live_credentials': 'postgresql://example:generated-sentinel@localhost',
        'keys': 'AGE-SECRET-KEY-1' + 'Q' * 58,
        'service_tokens': 'ghp_' + 'W' * 36,
        'personal_contact': 'qa@example.invalid',
        'assigned_credentials': "DJANGO_SECRET_KEY = 'test-only-value'",
        'static_mail_or_db': "MAIL_SMTP_HOST = 'test.invalid'",
        'personal_path': r'X:\Users\sample\file',
        'customer_record': '"storage_key": "abcd1234"',
        'database_or_backup': '-- PostgreSQL database dump\n',
        'local_or_company_identifier': BRAND.upper(),
    }.items():
        for codec in ('utf8', 'utf-16le', 'utf-16be', 'utf-32le', 'utf-32be'):
            require(kind in scan(specimen.encode(codec), True))
    for bad in (
        '.env',
        'Backups/dump.age',
        'Application/.local/dev-env.ps1',
        'x/private-attachments/a',
        'mail-settings.json',
        'report.xlsx',
        'app/../data.db',
    ):
        require(not name_ok(bad))


def collect(folder):
    pending = [folder]
    while pending:
        base = pending.pop()
        require(not base.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with os.scandir(base) as entries:
            for entry in entries:
                require(not entry.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                else:
                    yield Path(entry.path).relative_to(folder).as_posix()


def executable_sha(binary, *, candidate=False):
    require(binary.startswith(b'MZ'))
    digest = sha(binary)
    if candidate:
        # A new Inno build can differ by timestamp. Its identity is not a release approval.
        offset = int.from_bytes(binary[60:64], 'little')
        require(offset >= 64 and binary[offset : offset + 4] == b'PE\x00\x00')
        # Inno 6.7.3 pads the Windows version-resource values to fixed widths with spaces.
        description = 'Ticket Support System - Setup and maintenance'.ljust(60)
        version = (HERE.parents[2] / 'VERSION').read_text(encoding='ascii').strip().ljust(50)
        require(f'FileDescription\x00\x00{description}\x00'.encode('utf-16le') in binary)
        require(f'ProductVersion\x00{version}\x00'.encode('utf-16le') in binary)
    else:
        require(EXE_SHA is not None and digest == EXE_SHA)
    return digest


def ci_check(mode):
    compiler = W / 'inno/tools/ISCC.exe'
    require(compiler.resolve(strict=True) == compiler and sha(read(compiler)) == ISCC_SHA)
    for name in ('candidate.sha256', 'privacy.json', 'ci-candidate.json'):
        require(not os.path.lexists(W / name))
    if mode == 'ci-inputs':
        require(not os.path.lexists(W / 'ci-inputs.json'))
        if os.path.lexists(EXE.parent):
            require(EXE.parent.resolve(strict=True) == EXE.parent and not any(EXE.parent.iterdir()))
    else:
        require(EXE.parent.resolve(strict=True) == EXE.parent and list(EXE.parent.iterdir()) == [EXE])


def ci_receipt(mode, result):
    result.update(approved=False, compiler_sha256=ISCC_SHA)
    if mode == 'ci-candidate':
        require(parse(read(W / 'ci-inputs.json')) == dict(result, installer_sha256=None))
        result['verified'][0] = 'Unapproved compiler output scanned and hashed. No installation or release approval.'
    print('UNAPPROVED CI build. No release evidence generated.', flush=True)
    return W / (mode + '.json')


def audit(published=False, *, ci=None):
    global stage
    require(ci in (None, 'ci-inputs', 'ci-candidate') and not (published and ci))
    stage = 'scanner canaries'
    probe()
    stage = 'pinned release and compiler scripts'
    for folder in (W, PAYLOAD, HERE / 'src', HERE / 'inputs', Z.parent):
        require(folder.resolve(strict=True) == folder)
    if ci:
        ci_check(ci)
    installer_sha = None
    if ci != 'ci-inputs':
        require(EXE.parent.resolve(strict=True) == EXE.parent)
        binary = read(EXE)
        installer_sha = executable_sha(binary, candidate=ci == 'ci-candidate')
        check('compiler output', binary, False)
        del binary
    if published:
        dest = HERE / 'dist' / EXE.name
        require(dest.resolve(strict=True) == dest and sha(read(dest)) == EXE_SHA)
        require(read(dest.with_name(dest.name + '.sha256')).decode('ascii').strip() == EXE_SHA + '  ' + EXE.name)
        print('PASS published executable and checksum match audited compiler output', flush=True)
    includes = []
    extra = []
    for name, pin in INNO.items():
        data = read(HERE / 'src' / name)
        require(sha(data) == pin)
        check(name, data, True)
        if not name.endswith('.iss'):
            continue
        includes += re.findall(r'(?im)^\s*#.*$', data.decode('utf8'))
        extra.extend(line.strip() for line in data.decode('utf8').splitlines() if re.match(r'(?i)^\s*source\s*:', line))
    require(
        extra
        == [
            r'Source: "..\work\payload\Launchers\maintenance_links.ps1"; Flags: dontcopy',
            r'Source: "..\work\payload\Launchers\boot-process.ps1"; Flags: dontcopy',
            r'Source: "..\work\payload\Launchers\basic-user.ps1"; Flags: dontcopy',
            'Source: "stop-portal.ps1"; Flags: dontcopy',
            'Source: "boot-task.ps1"; Flags: dontcopy',
            r'Source: "..\work\payload\Application\scripts\lan-addresses.ps1"; Flags: dontcopy',
        ]
    )
    repair = (
        'aaa57890f754f0ef1043e1061873fe67272ee82e1f898a3c5b779495ee520889',
        '00a9197683634164e532179b947d343df03367adc9925ae2a109e28be4538588',
        'ae415b8d6a81e82e5e9e0ad6bfcba25a00b6db53742f14f4580e0e079ac63686',
    )
    repair_directive = '#define RepairManifests "' + '|'.join(repair) + '"'
    require(
        [entry.strip() for entry in includes]
        == [r'#include "..\work\files.iss"', repair_directive, '#include "maintenance.iss"']
    )
    print('PASS exact compiler scripts', flush=True)
    stage = 'base archive'
    require(sha(read(Z)) == ZIP_SHA)
    with zipfile.ZipFile(Z) as archive:
        base = parse(archive.read('Manifest.json'))
        original = base.pop('file_sha256')
        require(base['source_commit'] == COMMIT and base['configured'] is False)
        require(
            set(archive.namelist()) == set(original) | {'Manifest.json'}
            and len(archive.infolist()) == 7781 == len(original) + 1
        )
        require(CHANGES.keys() <= original.keys() and ADDITIONS.keys().isdisjoint(original))
        for name, pin in original.items():
            require(sha(archive.read(name)) == pin)
    print(f'PASS SHA-verified base ZIP and all {len(original):,} member hashes', flush=True)
    stage = 'manifest, source additions and compiler allowlist'
    for name, pin in ADDITIONS.items():
        original_file = HERE / ('src' if name.startswith('Launchers/') else 'inputs') / Path(name).name
        require(sha(read(original_file)) == pin)
    reconstructed = {**original, **CHANGES, **ADDITIONS}
    base.update(
        stage='9 - Windows release candidate',
        version='1.0.0',
        input_archive_sha256=ZIP_SHA,
        file_sha256=reconstructed,
    )
    manifest = (json.dumps(base, sort_keys=True, indent=2) + '\n').encode()
    # Pin the unchanged payload to the preceding manifest. Only the three independently
    # pinned launcher changes above may differ. Never take an expected digest from staging.
    previous = reconstructed.copy()
    del previous['Launchers/basic-user.ps1']
    previous['Launchers/open.ps1'] = '1b898a909c5d87771cf13a97aa2ecd01f3999f3b502b63b51a514c14d7abf0fe'
    previous['Launchers/maintenance_files.py'] = 'cfdc19619b58e33aec86c5d9386945e8cd204ec876b977205adfe6ceec3316ae'
    prior = (json.dumps(dict(base, file_sha256=previous), sort_keys=True, indent=2) + '\n').encode()
    require(sha(prior) == PREVIOUS_MANIFEST_SHA and repair[-1] == PREVIOUS_MANIFEST_SHA)
    manifest_sha = sha(manifest)
    require(read(PAYLOAD / 'Manifest.json') == manifest)
    expected = {**reconstructed, 'Manifest.json': manifest_sha}
    require(
        len(expected) == 7795 == len({name.casefold() for name in expected})
        and parse(read(W / 'approved.json')) == expected
    )
    entries = read(W / 'files.iss').decode('utf-8-sig').splitlines()
    from maintenance_files import OLD, REPAIR_DRAFTS

    require(REPAIR_DRAFTS == repair and set(repair).isdisjoint((*OLD, manifest_sha)))
    require(len(entries) == len(expected) + 2 and entries[0] == '#define ApprovedManifest "' + manifest_sha + '"')
    require(entries[1] == '#define PreviousManifests "' + '|'.join(sorted(OLD)) + '"')
    for name, line in zip(sorted(expected), entries[2:], strict=True):
        if not name_ok(name):
            print('Rejected path category, member', sorted(expected).index(name))
            require(False)
        relative = Path(name)
        dest = '{app}' + ('' if len(relative.parts) == 1 else '\\' + str(relative.parent))
        require(line == f'Source: "..\\work\\payload\\{relative}"; DestDir: "{dest}"; Flags: ignoreversion')
    require(set(collect(PAYLOAD)) == set(expected))
    print('PASS independently rebuilt manifest and exact compiler file list', flush=True)
    stage = 'payload hashes and privacy scan'
    sections = Counter()
    count = 0
    for name, pin in expected.items():
        data = read(PAYLOAD / name)
        require(sha(data) == pin)
        first = name.split('/')[0]
        sections[first] += 1
        require(not any(s in name.encode().lower() for s in HOST))
        check(name, data, first != 'Runtime')
        if data[:5] == b'PGDMP':
            require(False)
        if name.endswith('.gz'):
            require(name == 'Runtime/Python/Lib/site-packages/django/contrib/auth/common-passwords.txt.gz')
            check('pinned Django password validator list', gzip.decompress(data), False)
        count += len(data)
    stage = 'findings'
    require(sections == {'Application': 200, 'Launchers': 14, 'Runtime': 7580, 'Manifest.json': 1})
    require(reviewed == {reason: len(matches) for reason, matches in REVIEWED.items()})
    result = dict(
        result='PASS' if not hits else 'REVIEW',
        archive_sha256=ZIP_SHA,
        source_commit=COMMIT,
        installer_sha256=installer_sha,
        manifest_sha256=manifest_sha,
        unconfigured=True,
        base_zip_members_verified=len(original),
        unchanged_base_files=len(original) - len(CHANGES),
        reviewed_transformations=len(CHANGES),
        reviewed_additions=len(ADDITIONS),
        generated_manifest=1,
        exact_compiler_entries=len(entries) - 2,
        staged_files_verified=len(expected),
        staged_bytes=count,
        staged_counts=dict(sections),
        approved_inno_sources=len(INNO),
        preflight_resources=len(extra),
        scanner_probes_passed=57,
        verified=[
            'CI input audit only. Release approval and installed-tree checks are pending.'
            if ci
            else 'Compiled EXE matches the pinned candidate digest.',
            'Pinned Phase 3A ZIP and original file hashes, two reviewed code edits, '
            'reviewed setup scripts, key generator, license and regenerated manifest.',
            'Compiler inputs, destinations, script includes and staging membership match exactly. '
            'Shortcut preflight and process shutdown use pinned scripts.',
            'ASCII-compatible credential and private-key signatures, database dumps, '
            'live URLs, build-machine and known company identifiers, including UTF-16/32 markers.',
            'Customer records, personal paths, contact and hardcoded mail or secret settings '
            'checked separately for application, wizard and launcher content.',
            'Third-party runtimes pinned by digest, including Django’s compressed password-validation word list.',
        ],
        reviewed_matches=dict(reviewed),
        unresolved_findings=dict(hits),
        reviewed_allowlist='Eight pinned django/test package modules supply the Django test client used '
        'during setup. No application test fixtures are included.',
        scope='Static audit of the staged payload and installer. '
        'Compressed content requires separate installed-tree comparison. '
        'Pattern checks alone cannot prove absence of all personal information.',
    )
    if where:
        print('Review required. Categories and approved file names only:', where[:20], flush=True)
    require(not hits)
    report = ci_receipt(ci, result) if ci else REPORT
    require(report.parent.resolve() == report.parent)
    if os.path.lexists(report):
        require(parse(read(report)) == result)
    else:
        with report.open('x', encoding='utf8') as f:
            json.dump(result, f, indent=2)
            f.write('\n')
    print('PASS', len(expected), 'files,', count, 'bytes. Zero unresolved findings.', flush=True)


if __name__ == '__main__':
    try:
        require(sys.argv[1:] in ([], ['--published'], ['--ci-inputs'], ['--ci-candidate']))
        option = sys.argv[1] if sys.argv[1:] else ''
        audit(option == '--published', ci=option[2:] if option.startswith('--ci-') else None)
    except Exception as error:
        trace = error.__traceback__
        while trace.tb_next and trace.tb_next.tb_frame.f_code.co_name != 'require':
            trace = trace.tb_next
        sys.exit(f'Audit stopped at {stage} ({type(error).__name__}, line {trace.tb_lineno}).')
