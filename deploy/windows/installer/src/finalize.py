"""Verify and retain only non-sensitive results of the Phase 3F Windows trials."""

from scenarios import *
from html import escape


def trials():
    assert __debug__ and ROOT.name == 'installer'
    roots = list(WORK.glob('TSS-Trial-*'))
    assert len(roots) == 3
    for root in roots:
        target(root)
        assert not root.is_symlink() and digest(root / EXE.name) == SHA
        for imported in (False, True):
            assert not (target(root, imported)[1] / 'Database/postmaster.pid').exists()
    (standard,) = [r for r in roots if (r / C.name).exists()]
    (legacy,) = [r for r in roots if (r / OLD.name).exists()]
    (primary,) = [r for r in roots if (r / PRIOR.name).exists()]
    assert len({standard, legacy, primary}) == 3
    return standard, legacy, primary


def crosscheck(roots):
    first, second, third = roots
    values = set()
    for trial in (first, second):
        original, other = credentials(trial), credentials(trial, True)
        assert len(original) == len(other) == 3
        assert original[0] == other[0] and original[1] != other[1] and original[2] == other[2]
        values.update(original + other)
    assert len(values) == 8
    values.update(credentials(third))
    for root in (second, third):
        values.add((target(root)[1] / 'Docker/trial-only').read_bytes().strip())
    assert len(values) == 13 and min(map(len, values)) > 25
    markers = [
        b'trial@example.invalid',
        b'admin@example.invalid',
        b'customer@example.invalid',
        b'printer-check.txt',
        b'Receipt printer loses connection',
        b'The network light turns amber when the cable moves.',
    ]
    needles = [s.decode('ascii').encode(fmt) for s in [*values, *markers] for fmt in ('ascii', 'utf-16le')]

    def scan(raw):
        if any(n in raw for n in needles):
            raise ValueError('Test data signature detected. Withhold release and review the local scan.')

    scan(EXE.read_bytes())
    assert len(APPROVED) == 7617
    for name, expected in APPROVED.items():
        raw = (D / 'work/payload' / name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == expected
        scan(raw)
    logs = [p for r in roots for p in r.glob('setup-*.log')]
    assert len(logs) >= 25
    for log in logs:
        scan(log.read_bytes())
    return dict(
        distinct_test_secrets=len(values),
        synthetic_record_markers=len(markers),
        setup_logs=len(logs),
        payload_files=len(APPROVED),
        installer_checked=True,
        formats=['ASCII', 'UTF-16LE'],
        matches=0,
    )


def evidence():
    roots = trials()
    privacy = json.loads((WORK / 'privacy.json').read_bytes())
    wizard = json.loads((WORK / 'wizard.json').read_bytes())
    links = json.loads((WORK / 'link_trial.json').read_bytes())
    assert links['script_sha256'] == APPROVED['Launchers/maintenance_links.ps1']
    assert (
        links['observed_link_creations'] == links['observed_link_rollbacks'] == len(links['conflicts_preserved']) == 3
    )
    assert all(
        links[k]
        for k in [
            'staging_unchanged_on_failure',
            'unrelated_link_unchanged',
            'same_folder_retry',
            'test_folder_removed',
        ]
    )
    assert privacy['result'] == 'PASS' and not privacy['unresolved_findings']
    assert privacy['installer_sha256'] == digest(EXE) == SHA
    assert wizard['manifest_sha256'] == privacy['manifest_sha256'] == APPROVED['Manifest.json']
    assert wizard['version'] == '0.3.3-preview' and privacy['unconfigured']
    assert privacy['exact_compiler_entries'] == privacy['staged_files_verified'] == 7617
    assert privacy['scanner_probes_passed'] == 57 and sum(privacy['reviewed_matches'].values()) == 16
    assert len(wizard['paths_summaries_cancellations']) == 11 and wizard['unchanged_simulated_folders']
    for key in ('setup', 'maintenance'):
        assert digest(D / 'src' / (key + '.iss')) == wizard[key + '_sha256']
    moves = json.loads((WORK / 'move_trial.json').read_bytes())
    assert moves['maintenance_sha256'] == wizard['maintenance_sha256'] and moves['test_folder_removed']
    assert {c['case']: c['result'] for c in moves['checks']} == {
        'existing_destination': 'blocked',
        'temporary_lock': 'moved',
        'destination_during_retry': 'blocked',
        'persistent_lock': 'blocked',
    }
    assert all(c['original_bytes_preserved'] for c in moves['checks'])
    results = []
    for r in roots:
        for line in (r / 'results.jsonl').read_text(encoding='utf8').splitlines():
            record = json.loads(line)
            assert record['sha256'] == SHA
            results.append(record['check'])
    for check in [
        'Fresh v0.3.3',
        'Encrypted weekly backup',
        'v0.3.3 copied a v0.3.0',
        'Imported sign-in',
        'standard upgrade from ccd69450c022',
        'standard upgrade from 537ce40c7310',
        'imported upgrade from 5217188fc138',
        'Repaired altered imported code',
        'imported repair kept',
        'imported uninstall removed',
        'standard uninstall removed',
        'standard reconnect kept',
        'imported reconnect kept',
        'Occupied port refused',
        'Unknown maintenance action',
        'Rejected absent retained data',
        'Startup failure after switch',
        'Preserved conflicting Desktop',
        'Preserved conflicting Programs',
        'Preserved conflicting Startup',
        'Fresh setup retried',
        'Independent post-switch check',
    ]:
        assert any(s.startswith(check) for s in results), check
    assert sum(s.startswith('Repeat reconnect safely rejected') for s in results) == 2
    assert sum(s.startswith('standard upgrade kept') for s in results) == 2
    for root, imported, startup in [
        (roots[0], False, True),
        (roots[0], True, False),
        (roots[1], False, True),
        (roots[1], True, False),
        (roots[2], False, False),
    ]:
        app, state = target(root, imported)
        assert digest(app / 'Manifest.json') == APPROVED['Manifest.json']
        assert Path((app / 'Application/.local/state-dir.txt').read_text(encoding='utf-8-sig')) == state
        assert all((root / 'Shell' / d / (app.name + '.lnk')).is_file() for d in ('Desktop', 'Programs'))
        assert (root / 'Shell/Startup' / ('Start ' + app.name + '.lnk')).exists() == startup
        assert not any(state.glob('maintenance-*')) and not any(state.glob('*.pending'))
    checks = crosscheck(roots)
    return dict(
        version=wizard['version'],
        filename=EXE.name,
        sha256=SHA,
        bytes=EXE.stat().st_size,
        utc=datetime.now(timezone.utc).isoformat(),
        decision='ISOLATED TESTS PASSED',
        privacy=privacy,
        crosscheck=checks,
        wizard=wizard,
        isolated_checks=results,
        shortcut_transaction=links,
        folder_switch=moves,
    )


def independent_start(root):
    app, state = target(root)
    assert digest(app / 'Manifest.json') == APPROVED['Manifest.json']
    assert not (state / 'Database/postmaster.pid').exists()
    before = inventory(state)
    rc = sp.run(
        [
            app / 'Runtime/Python/python.exe',
            '-I',
            '-B',
            app / 'Launchers/maintenance_check.py',
            '--action',
            'repair',
            '--state',
            state,
            '--startup',
        ],
        cwd=app / 'Application',
        timeout=360,
        stdin=sp.DEVNULL,
        stdout=sp.DEVNULL,
        stderr=sp.DEVNULL,
        creationflags=FLAGS,
    ).returncode
    assert rc == 0 and before == inventory(state)
    ok(root, 'Independent post-switch check on installed fresh portal left every state file unchanged')


def report(data):
    checks = data['crosscheck']
    rows = [
        (
            'Pass',
            'Shortcut conflicts',
            'Desktop, Start menu and Startup collisions were detected before extraction. All three '
            'existing shortcuts were untouched. Clearing the conflicts and retrying setup in the same '
            'folder worked.',
        ),
        (
            'Pass',
            'Late failure',
            'A separate test of the packaged shortcut script blocked the final data move. Windows '
            'recorded three created shortcuts and their removal. Unrelated files and staged data were '
            'unchanged. Retry succeeded.',
        ),
        (
            'Pass',
            'Reconnect retained data',
            'Uninstalled and reconnected both standard and imported portals. Each original '
            'administrator signed back in. All 35 table checksums and the attachment matched. '
            'Repeating Reconnect on an installed portal was refused.',
        ),
        (
            'Pass',
            'Windows folder locks',
            'The folder switch retried after a temporary lock and stopped safely after ten seconds '
            'under a persistent lock. No existing destination was overwritten, including a folder '
            'created during a retry. These four checks used the exact installer function with '
            'disposable Windows folders.',
        ),
        (
            'Pass',
            'Automatic rollback',
            'After the switch from 0.3.2, the test reserved the configured web port and the new server '
            'failed to start. Setup restored the exact old application and shortcuts. The old login '
            'and data worked. The subsequent normal upgrade passed.',
        ),
        (
            'Pass',
            'First sign-in and restore',
            'Setup created an empty PostgreSQL 17 database. The one-time code was removed after the '
            'first administrator claim. Sign-in and the background launcher worked. A restored '
            'encrypted backup matched 35 tables and the test attachment.',
        ),
        (
            'Pass',
            'Import and upgrade',
            'Imported a stopped 0.3.0 portal with 35 tables and 32 sequences. The original files and '
            'historical backups survived. Upgraded standard 0.3.0 and 0.3.2 installations and an '
            'imported 0.3.1 copy. The copied portal kept email paused.',
        ),
        (
            'Pass',
            'Repair and removal',
            'Repaired an altered program file and a missing shortcut. The changed file was kept '
            'separately. Uninstall preserved every pre-existing data file and the recovery keys. '
            'Maintenance backups were independently decrypted and checked.',
        ),
        (
            'Pass',
            'Safety checks',
            'Setup refused an occupied port, unsupported operation, custom destination, incorrect or '
            'missing target, interrupted maintenance, and attempts to create a fresh portal over '
            'retained files.',
        ),
        (
            'Pass',
            'Wizard navigation',
            'Eleven checks on private Windows desktops covered all six operations, both installation '
            'types, summaries, invalid port handling and cancellation. Installation was disabled for '
            'this separate wizard test.',
        ),
        (
            'Pending',
            'Clean Windows machine',
            'Administrator approval, system folder permissions, real Windows shortcuts, prerequisites '
            'on a clean PC, interactive Finish and startup after reboot remain unverified.',
        ),
    ]
    body = ''.join(
        f'<tr><td class="{status}">{status}</td><th scope="row">{label}</th><td>{escape(text)}</td></tr>'
        for status, label, text in rows
    )

    def items(lines):
        return '<ul>' + ''.join('<li>' + escape(line) + '</li>' for line in lines) + '</ul>'

    output = f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Phase 3F · Windows installer verification</title>
<style>
body{{max-width:960px;margin:3em auto;padding:0 5%;color:#172c40;font:16px/1.55 "Segoe UI",sans-serif}}\
h1,h2{{line-height:1.2}}\
h2{{margin:1.6em 0 .6em}}\
header{{border-bottom:2px solid #143c5b}}\
.decision{{border-left:5px solid #13634e;background:#e2f6ed;padding:1em}}\
table{{border-collapse:collapse;width:100%}}\
td,th{{text-align:left;vertical-align:top;padding:.65em;border-bottom:1px solid #d1dce4}}\
thead{{background:#eaf1f7}}\
td:first-child,summary{{font-weight:600}}\
th[scope=row]{{width:24%}}\
.Pass{{color:#036247}}\
.Fail{{color:#aa2513}}\
.Gap,.Pending{{color:#854b02}}\
code{{overflow-wrap:anywhere}}\
details{{margin:1em 0}}\
summary{{cursor:pointer}}\
@media print{{body{{font-size:10pt;margin:0}}\
tr{{break-inside:avoid}}}}
</style>
<header>Ticket Support System · Phase 3F · {data['utc'][:10]} UTC
<h1>Windows installer verification</h1></header>
<p class="decision"><strong>The three fixes passed isolated testing.</strong> Version 0.3.3 is an unsigned\
 preview. Keep the working portal unchanged until clean-machine testing is complete.</p>
<p>Tests used the unmodified Windows x64 executable in silent, non-administrator trial mode with temporary\
 application, data and shortcut folders. All records were synthetic. The live portal and its data were outside\
 the test scope.</p>
<h2>Test results</h2><table><thead><tr><th>Result</th><th>Test</th><th>Observation</th></tr></thead>\
<tbody>{body}</tbody></table>
<h2>What went into the installer</h2>
<p>The approved archive supplied 7,604 unchanged files and two reviewed edits. Ten named additions and a\
 generated manifest brought the total to 7,617. All 57 scanner checks passed. Review of 16 broad matches found\
 code labels, vendor documentation, fonts and file format markers. No finding remains unresolved.</p>
<p>The tests checked the executable, the uncompressed files and {checks['setup_logs']} test setup logs for\
 {checks['distinct_test_secrets']} distinct test credentials and {checks['synthetic_record_markers']}\
 synthetic record markers in ASCII and UTF-16LE. None were found. Known-source comparisons and pattern checks\
 cannot rule out every possible private string.</p>
<h2>How recovery works</h2>
<p>After uninstalling, run Setup under the original Windows account and choose <strong>Reconnect data kept\
 after uninstalling</strong>. Select the original standard or imported location. Keep the private data folder,\
 recovery keys and uninstall backup together. Setup checks permissions, makes a new verified backup and tests\
 startup before restoring access. It leaves automatic startup off.</p>
<p>For upgrades, setup switches the application, starts the installed web server against a private database\
 copy, and uses the installed launcher to check the login page and server identity on the configured port.\
 Failure restores the previous application before the upgrade finishes. This check does not cover later\
 reboots, background jobs or crashes after completion.</p>
<p>These tests used matching PostgreSQL 17 schemas with stopped portals, workers and databases. They do not\
 certify a migration of the working portal. The clean-machine check is deferred by request.</p>
<details><summary>Isolated test evidence</summary>{items(data['isolated_checks'])}</details>
<details><summary>Wizard controls and limits</summary>{items(data['wizard']['paths_summaries_cancellations'])}\
{items(data['wizard']['limitations'])}</details>
<h2>Tested file</h2><p><code>{escape(EXE.name)}</code> · {data['bytes']:,} bytes\
<br>SHA-256 &nbsp;<code>{SHA}</code>\
<br>Source commit &nbsp;<code>{data['privacy']['source_commit']}</code></p>
</html>"""
    assert output.count('<th scope="row">') == len(rows) and SHA in output
    return output


def publish():
    data = evidence()
    html = report(data)
    folder = ROOT / 'dist'
    assert folder.resolve(strict=True) == folder and not any(folder.iterdir())
    assert not any(s in html for s in ('AGE-SECRET-KEY-1', 'TSS-Trial-', 'PGPASSWORD=', 'C:' + chr(92) + 'Users'))
    (WORK / 'verification.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf8')
    out = folder / 'Phase-3F-verification.html'
    out.write_text(html, encoding='utf8')
    assert out.read_text(encoding='utf8') == html
    with EXE.open('rb') as src, (folder / EXE.name).open('xb') as dst:
        shutil.copyfileobj(src, dst)
    assert digest(folder / EXE.name) == digest(EXE) == SHA
    (folder / (EXE.name + '.sha256')).write_text(SHA + '  ' + EXE.name + '\n', encoding='ascii')
    print(data['decision'], len(data['isolated_checks']), 'receipts', data['crosscheck'], flush=True)


def remove_trials():
    # Only remove the three trials after preserving and validating their sanitized results.
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    evidence_file = WORK / 'verification.json'
    saved = json.loads(evidence_file.read_bytes())
    assert saved['sha256'] == SHA and saved['crosscheck']['matches'] == 0
    assert (ROOT / 'dist/Phase-3F-verification.html').read_text(encoding='utf8') == report(saved)
    expected = Path(__file__).absolute().parents[4] / 'deploy/windows/installer/work'
    assert expected == WORK == WORK.resolve(strict=True)
    assert digest(ROOT / 'dist' / EXE.name) == SHA
    roots = trials()
    for root in roots:
        assert root.parent == expected and root.resolve(strict=True) == root
        assert re.fullmatch('TSS-Trial-[0-9a-f]{12}', root.name)
        fixture.check_trial_tree(root)
        assert not list(root.rglob('postmaster.pid'))
        assert all(
            json.loads(line)['check'] in saved['isolated_checks']
            for line in (root / 'results.jsonl').read_text(encoding='utf8').splitlines()
        )
    for root in roots:
        assert root.resolve(strict=True) == root and root.parent == expected and digest(root / EXE.name) == SHA
        shutil.rmtree(root)
        assert not root.exists()
        print('Removed verified disposable test folder', root.name, flush=True)
    assert not list(WORK.glob('TSS-Trial-*')) and digest(EXE) == SHA
