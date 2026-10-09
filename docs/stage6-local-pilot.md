# Stage 6 — local pilot

The user selected a local pilot on 1 October 2026. Public hosting and a domain are undecided. The engineering checks below prepare a pilot; staff/customer acceptance and public launch remain separate gates.

This runbook describes the isolated 1 October pilot database. The later full demo reset changed accounts and cases in the main development database; it did not update the isolated pilot clone. Check which database your environment selects before using credentials or resetting data.

## Security and local topology

- Portal and admin login share database-backed django-axes 8.3.1. Ten failed attempts lock the username or source address for 15 minutes; successful login clears failures. Attempts during lockout do not extend the timer. Shared-office addresses can temporarily affect colleagues; an administrator can use `python manage.py axes_reset` to clear attempts after investigating. Add edge-level request limiting when a host is selected. Forwarded addresses are not trusted by application code.
- `config.production` rejects missing/wildcard hosts and weak secrets, disables debug, redirects to HTTPS, and uses secure cookies and HSTS. HSTS is initially one hour without includeSubDomains/preload: those two deployment warnings are intentional until a real domain and its subdomains are confirmed. They are not silenced. Increase HSTS after the domain is validated.
- Caddy terminates TLS on loopback port 8041; HTTP port 8042 redirects to it. Waitress listens only on 127.0.0.1:8040 and trusts only the loopback proxy's forwarded IP/protocol headers. Static files come only from collected static storage; private files always go through Django authorization. The local certificate is valid for localhost/127.0.0.1 for 30 days. It was verified explicitly in tests; no OS certificate trust or firewall settings were changed.
- Database `support_pilot_20261001` is an isolated restore, separate from the existing development database. `support_pilot_runtime` has table/sequence data privileges, no superuser/role/database creation and no schema CREATE permission. Use an owner account only for migrations and backups/restores.
- Existing user/role data is preserved in the clone. A separate `pilot.admin` requires password change on first login. The employee pilot uses the Customer role, consistent with the agreed three roles. Credentials, environment files, TLS private key and recovery identity are only in ignored `.local/stage6/`; never commit or reuse them for a public host.

## Recovery

`scripts/recovery.py` uses PostgreSQL's native custom-format dump and age public-key encryption. An encrypted archive contains the dump, private UUID files, per-file SHA-256 hashes and row-count/content hashes for every public database table. It refuses overwrite, checks for changes during backup, and requires every approved attachment referenced by the database to exist with the recorded byte size. Rejected/storage-failed rows may legitimately have no file. Restore accepts only a new `support_restore_*` or `support_pilot_*` database and a new file directory; it verifies decrypted files before restoring and verifies every table afterwards. It never drops an existing database.

Before backup, stop the application and all upload/retry/cleanup writers. This is a small-pilot maintenance-window backup, not an online snapshot system. Scratch plaintext exists briefly under the backup destination and is removed when the command exits; restrict that directory to the operator/service account. An interrupted process may leave scratch data that the operator must remove after checking its resolved path. Protect and copy the age identity separately from encrypted backups: losing it makes recovery impossible.

Load the maintenance environment (PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE) without printing credentials, then:

```powershell
.venv/Scripts/python.exe scripts/recovery.py --age <age.exe> --pg-bin <postgres-bin> backup --files <private-root> --output <new-backup.age> --recipients <public-recipient.txt> --quiesced
.venv/Scripts/python.exe scripts/recovery.py --age <age.exe> --pg-bin <postgres-bin> restore --backup <backup.age> --identity <private-identity.txt> --database support_restore_YYYYMMDD --files <new-private-root>
```

Take a backup before every migration. For rollback, stop writers, restore the matched database/files into new targets, check out the corresponding code commit, point environment variables at those targets, run checks and verify case/file access before reopening. Never combine a restored database with unrelated current files. Preserve the failed deployment and its backup for investigation.

Before public launch, select an off-machine encrypted destination, schedule daily maintenance backups with 30-day retention and alert on any failed/missing backup. Proposed recovery point is up to 24 hours; recovery time must be agreed after a rehearsal on the chosen host. Scheduling and remote retention are not enabled on this personal local pilot.

## Reproducible checks

```powershell
.venv/Scripts/python.exe manage.py test --noinput
.venv/Scripts/python.exe -m unittest scripts.test_recovery
.venv/Scripts/python.exe manage.py check --deploy --settings=config.production
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
```

## Verified evidence — 1 October 2026

- PostgreSQL: all 110 application tests passed, including login lockout/cool-off, forged forwarded addresses, CSRF, forged message audience and transactional rollback. Both standalone recovery checks passed; no model migrations are pending.
- Deploy checks: only W005 (HSTS includeSubDomains) and W021 (HSTS preload) remain intentionally disabled until the hosting/domain decision. HTTPS certificate verification, secure cookies, redirect, HSTS and no-sniff headers passed.
- Browser: 21 HTTPS checks across Admin, Staff and Customer covered secure sessions, keyboard description tabs, identity population, retained invalid-form drafts, optional issue date, 320/390px layouts and public/internal composer access.
- Two isolated case lifecycles exercised customer submission, staff submission for an employee using Customer permissions, claiming, collaboration, private priority, handover, waiting, resolution, closure and reopening, with four real ClamAV-approved files. Customer visibility and cross-requester denial passed.
- Final encrypted backup restored to `support_restore_20261001_final` with every public table's count/content hash and every file hash matching. All four restored downloads matched their bytes; both customers were denied internal files. Tampered ciphertext was rejected before database creation. An empty storage directory against a database containing approved files was rejected.
- Fresh independent review found one important recovery omission: an empty/wrong attachment root could previously be certified. The fix checks database references on backup and restore; its regression check failed before the fix and passed afterwards. No other actionable findings or deferred minors.

Local logs, browser checks/screenshots, isolated credentials and backup material live in ignored `.local/stage6/` and `.local/backups/`. The existing development database was not reset.

## Running this local pilot

Open `https://localhost:8041/`. The self-signed local certificate is not installed into OS trust, so a normal browser may show a certificate warning. Test automation trusted only this specific certificate. A public deployment must use a normally trusted certificate.

The local database and ClamAV daemon must be running first. Use the existing PostgreSQL data directory and `.local/clamav/clamav-1.4.6.win.x64/clamd.conf`; do not initialize a replacement database. In separate terminals at the application checkout:

```powershell
. ./.local/stage6/pilot-env.ps1
.venv/Scripts/waitress-serve.exe --listen=127.0.0.1:8040 --trusted-proxy=127.0.0.1 --trusted-proxy-headers="x-forwarded-for x-forwarded-proto" config.wsgi:application
```

```powershell
.local/tools/caddy/caddy.exe run --config .local/stage6/Caddyfile --adapter caddyfile
```

Existing demo accounts use the local credential file; the separate pilot admin credential is in `.local/stage6/pilot-admin.json` and requires a password change. These local setup files and short-lived TLS certificate are machine-specific and are not distributed in Git.

## Decisions and remaining acceptance

- Local-only pilot follows the user's hosting decision. Cost: this does not establish public production readiness; hosted TLS and scheduled off-machine backups remain necessary.
- Employee pilot accounts use Customer permissions, preserving the agreed three roles. Cost: there is no separate employee permission tier.
- The reviewer did not independently run proxy/database/restore checks; direct HTTPS, database-grant and restored-download checks supply that evidence. Cost: verification is limited to this local topology and must be repeated on the chosen host.
- Human staff/customer acceptance cannot be substituted by automation. Cost: access should not be opened as an accepted release until the users complete and sign off the pilot.

## Public-launch gates

- Select hosting/domain; configure a trusted public TLS certificate, service startup/restarts, proxy limits, restricted database/firewall access, monitoring and dependency updates.
- Store production secrets outside the checkout; provision separate real accounts with first-login password changes.
- Schedule and monitor daily encrypted off-machine backups, keep the decryption identity separately and repeat a full restore on the host.
- Have named support staff and a customer complete the pilot and record sign-off. Automated walkthroughs are engineering evidence, not human acceptance.
- Provider-neutral email is implemented in [Stage 7](stage7-email.md), disabled until a mailbox is configured and tested.

References: [Axes installation](https://django-axes.readthedocs.io/en/stable/2_installation.html), [age](https://github.com/FiloSottile/age), [Caddy](https://caddyserver.com/docs/).
