# Developer guide

[First installation](../README.md) · [Administration](administrator.md) · [Case lifecycle](case-lifecycle.md) · [Reporting fields](data-dictionary.md)

## Prepare a clean checkout

Use Python 3.12 and a separate checkout. Keep local credentials, Docker keys, runtime folders, logs, uploads, test databases and backup archives outside version control. Do not copy a running installation's `.local` or `.portable` into a development checkout.

```sh
git clone https://github.com/blaster3618/ticket-managing-system.git
cd ticket-managing-system
```

On Windows, open PowerShell in the checkout.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On macOS or Linux, use a shell in the checkout.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
```

Install dependencies and run the isolated checks from the directory containing `manage.py`.

```sh
python -m pip install -r requirements.txt
python manage.py check --settings=config.test_settings
python manage.py makemigrations --check --dry-run --settings=config.test_settings
python manage.py test accounts tickets mail_integration --settings=config.test_settings
python -m unittest discover -s scripts/tests
python -m unittest config.tests.test_pilot
```

By default the Django tests use in-memory SQLite, fast password hashing and disabled email. SQLite skips the PostgreSQL tests. [Portal checks](../.github/workflows/checks.yml) runs the suite on both databases for pushes and pull requests, plus runtime and launcher checks on Linux and Windows. The workflow uses disposable test credentials and has read-only repository access.

Run the same formatter locally. The project limits Python lines to 120 characters and excludes generated migration history. Wrap any long strings and comments that the formatter leaves intact.

```sh
python -m pip install ruff==0.15.7
ruff format .
ruff format --check .
ruff check --select E501 .
```

With Node.js and Docker Compose installed, run the browser-script tests and validate Compose.

```sh
node --test scripts/tests/attachments.test.cjs scripts/tests/session-idle.test.cjs scripts/tests/sidebar.test.cjs
docker compose config --quiet
```

On Windows, test the optional sign-in setup and launchers. The last script checks Docker startup, native and Docker selection, browser opening and reuse of a running portal. It simulates the browser, portal and Docker services.

```powershell
powershell -NoProfile -File .\scripts\tests\test-enable-startup.ps1
powershell -NoProfile -File .\scripts\tests\test-windows-production.ps1
powershell -NoProfile -File .\scripts\tests\test-check-iis.ps1
powershell -NoProfile -File .\scripts\tests\test-start-portable.ps1
```

Tests live under `tests/` inside `accounts/`, `tickets/`, `mail_integration/`, `config/` and `scripts/`. For a focused Django run, use a dotted path such as `python manage.py test tickets.tests.test_queue_presentation --settings=config.test_settings`. The full app command above still discovers every application test. Keep `config/test_settings.py` in place as the settings module. Docker excludes the test packages from the runtime image.

The IIS diagnostic test uses synthetic site and certificate data. On Linux the Python suite tests release switching with stubbed service commands and disposable directories. Run `sh -n deploy/linux/release.sh` and `caddy adapt --config deploy/linux/Caddyfile.example --adapter caddyfile` to check syntax without starting services.

## Run a PostgreSQL integration test

Use an isolated PostgreSQL server with a development role that can create test databases. Create a database owned by that role, for example `tickets_dev`. Set these environment variables only in the development shell, using your own credentials.

| Variable | Development value |
| --- | --- |
| `PGHOST`, `PGPORT` | Development host and port, for example `127.0.0.1` and `5432` |
| `PGDATABASE`, `PGUSER`, `PGPASSWORD` | Development database, role and private password |
| `PORTAL_TEST_POSTGRES` | `1` to run the isolated test settings against PostgreSQL |
| `DJANGO_SECRET_KEY` | A fresh random development secret for browser work |
| `PRIVATE_ATTACHMENT_ROOT` | An empty private directory dedicated to this checkout |
| `PORTAL_MAIL_ENABLED` | `0`. Use a clean checkout without saved mail settings. |

Verify that `test_tickets_dev` is unused. Django creates and removes the test database. Stop and investigate if asked to delete an existing database.

```sh
python manage.py test accounts tickets mail_integration --settings=config.test_settings
```

To include the real browser-endpoint backup and recovery tests, also set `PORTAL_PG_BIN` to the matching PostgreSQL client directory and `PORTAL_BACKUP_AGE` to the age executable. Point `PORTAL_TEST_BACKUP_KEYS` at a private temporary directory containing a disposable age key pair named `test-identity.txt` and `test-recipient.txt`. Never use installation keys. The tests use Django's test database, a temporary uploads directory and the normal maintenance lock.

Unset `PORTAL_TEST_POSTGRES` to return to SQLite. For local browser work, point the shell at the empty development database and set `DJANGO_DEBUG=1`. Use `config.settings` with this loopback-only server.

```sh
python manage.py migrate --settings=config.settings
python manage.py createsuperuser --settings=config.settings
python manage.py runserver 127.0.0.1:8000 --settings=config.settings
```

Open [local administration](http://127.0.0.1:8000/admin/) and create test accounts. The development server alone does not run mail, deadlines or backups. Test the full supervisor with an [isolated native installation](native-install.md) or the [portable launcher](../README.md#install-with-docker) on an isolated Docker engine. A second folder can share the same Compose volumes as the first.

## Where to make changes

| Location | Responsibility |
| --- | --- |
| `accounts/` | Identity, roles, customer groups, companies and account preferences |
| `tickets/forms.py`, `queries.py`, `workflow.py` and `views.py` | Input validation, visibility, case transitions and HTTP actions |
| `templates/` and `static/` | Portal pages and browser behaviour |
| `mail_integration/` | Mail configuration, queue, delivery, inbound review and Sent copies |
| `config/` | Django settings, URLs and runtime checks |
| [launchers/](../launchers/) | Native and Docker startup scripts. Both run from the project root. |
| [deploy/docker/](../deploy/docker/) | Container setup and application startup |
| [deploy/windows/](../deploy/windows/), [deploy/linux/](../deploy/linux/) and [deploy/layout/](../deploy/layout/) | Production services and [release management](deployment-layout.md) |
| [scripts/](../scripts/) | Worker supervision, backups, restore and Windows sign-in setup |

In the database, `accounts.Company` represents a **Group** and `accounts.Entity` represents a **Company**. A case's `company_id` is its group, and `entity_id` must belong to that group. Preserve submitted labels when changing relationships. Group summaries, conversation access, attachment access and reporting permissions are separate checks.

## Upgrade an existing database

Before upgrading from `66f3d91`, review the following read-only queries against a restored copy. They find cases with no group, conflicting company names and existing rows that could become a parent.

```sql
SELECT id FROM tickets_ticket WHERE company_id IS NULL;

SELECT company_id, upper(trim(name)) AS company_key, count(*)
FROM accounts_entity
GROUP BY company_id, upper(trim(name))
HAVING count(*) > 1;

SELECT g.id AS group_id, e.id AS company_id, e.name, e.active
FROM accounts_company AS g
JOIN accounts_entity AS e ON e.company_id = g.id
WHERE upper(trim(e.name)) = upper(trim(g.name));
```

1. Resolve any missing group from verified case history. Review duplicates with the data owner. Check padded names and inactive matches in the third query. A case-insensitive match to the trimmed group name becomes active as the parent. Extra spaces in an existing company name can block creation. Never discard a case to pass a migration.
2. On the restored copy, run `python manage.py migrate --plan`, then `python manage.py migrate --noinput` and `python manage.py check` with the correct environment. Apply all pending migrations through Django.
3. `accounts.0016` creates or reuses a parent for each group, adds uniqueness and parent protection, and installs PostgreSQL triggers. `tickets.0030` links missing company IDs to the group's parent and requires both keys. `accounts.0017` saves each user's page size, initially 30, with a range of 1–500.
4. `accounts.0018` starts existing groups as active. PostgreSQL checks parent deletion at commit so Django can remove the companies and their unused group together. Moving or demoting a parent still fails immediately. Test archive and restore on a group with history. Confirm that deletion succeeds only for an unused group and that deleting its parent separately fails.
5. Compare case and attachment counts, existing company links, submitted labels, permissions and mail configuration with the pre-upgrade copy. Test that the parent appears once and can be renamed independently. Confirm that another group's company is rejected. Test page size after signing out and with a second account.
6. For the actual upgrade, use the [maintenance procedure](maintenance.md#updates). Stop writers, take a final encrypted backup and preserve the corresponding key, configuration and code revision. Docker applies migrations at startup. Native installations require manual migration before restart.

Reversing `accounts.0018` discards the archive flags and reinstates the original parent guard. Record archived group IDs before a rollback. Recover deleted groups from the matching backup.

**Rollback.** Stop writes. Restore the matching pre-upgrade backup and application revision in isolation. Verify access, attachments and mail settings before switching back. Reversing schema migrations alone leaves backfilled links and parent rows behind. Reconcile any work created after the backup before resuming service.

## Windows installer preview

The [installer sources](../deploy/windows/installer/) target Windows x64 and PostgreSQL 17. Version 0.5.0-preview adds software updates and recognizes the reviewed 0.3.0–0.3.3 preview manifests. It has no release approval. Administrator elevation, system-wide permissions, real shortcuts and reboot behavior still need a disposable Windows machine.

### Automatic preview builds

After both portal checks pass, pushes to `master` and branches under `ticket-portal/installer-preview/` build an unsigned Windows preview. Pull requests run the tests only. Find the preview under **Actions → Portal checks → Artifacts** for seven days. The artifact contains the EXE, `SHA256SUMS.txt` and `build-manifest.json`. Compare the EXE hash with the checksum before moving it to a disposable test PC. The manifest identifies the repository, workflow run, build commit and reviewed application commit.

The workflow starts the unpacked application with disposable PostgreSQL data and tests backup and restore. It checks synthetic upgrade inputs, audits all staged files, compiles Setup and scans the result. It never runs Setup, signs code, creates tags or publishes releases. Keep production use blocked until a separate installer qualification and approval.

For a local preview, use a fresh, short-path Windows clone with full Git history, Git, PowerShell and Python 3.11 x64 on PATH. Run `./deploy/windows/installer/build-preview.ps1` from the repository root. The three output files appear under `deploy/windows/installer/work/preview/`. Keep all generated files out of Git.

The application inputs come from Git at `f138cd5`. If packaged code changes, the build stops to prevent a stale preview. Review the new input tree and update the bundle, staging, installer and independent privacy pins together. The root `VERSION` must match the Inno preview version and filename. Never copy an unapproved CI digest into a release pin.

### Stable release contract

The [administrator checks](maintenance.md#check-for-a-release) use the public GitHub latest release endpoint. Only a published, stable tag of the form `vX.Y.Z` is eligible. The portal treats notes as plain text. The signed manifest authenticates the installer, independent of the notes. The preview workflow cannot publish releases or generate approval signatures.

After a separate qualification and approval, a release owner would attach the Windows x64 installer, `release-manifest.json` and `release-manifest.sig`. The UTF-8 JSON object must have exactly five fields.

| Field | Required value |
| --- | --- |
| `repository` | The configured GitHub `owner/repository`, including case |
| `version` | Stable `X.Y.Z` matching the tag and the release's `VERSION` |
| `file` | `TicketSupportSetup-X.Y.Z-x64.exe` |
| `size` | Integer byte count, at most 256 MiB |
| `sha256` | SHA-256 of the final installer as 64 lowercase hexadecimal digits |

The signature file contains the base64 Ed25519 signature over the exact manifest bytes, including any final newline. Keep the private signing key off the portal and outside the repository. Distribute the public key through a separately trusted channel. The portal verifies the manifest on each download, requires the same approved file and streams only the verified bytes. The shared update cache under the runtime log directory can be discarded. Changing the repository or key invalidates it.

### Installer qualification

Use only synthetic data and disposable keys. Keep the installer hash and payload manifest hash with each test result. Different builds can share the same preview version. Use the matching installer for repair and uninstall.

1. Test a clean install without configuring public access or an update source. Claim the first administrator once. Follow the [handover rehearsal](maintenance.md#rehearse-and-switch) and restore a backup to an unused destination.
2. Import a stopped native portal on another port. Compare source files, table contents, sequences, attachments and recovery history. Check that mail stays paused and that a generated local link uses the new port. Preserve custom addresses.
3. Exercise both switch and startup failures in trial mode. Check the original application, data, shortcuts and sign-in after rollback. Then upgrade successfully, repair a damaged file and missing shortcut, uninstall and reconnect. Verify the new encrypted backup after each operation. Keep the original installation offline during checks.

For an isolated Windows trial, use a non-administrator account. Copy the audited binary into a new private `work/TSS-Trial-<12 lowercase hex digits>` folder under the installer project. Redirect temporary files there. Run one copy at a time with `/CURRENTUSER /TRIAL=1 /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-` and `/PORT=<unused loopback port>`. Keep the trial's Program Files, ProgramData and Shell folders inside that directory. Run `src/exercise.py` with the absolute trial path before claiming the first administrator. The [earlier trial scripts](https://github.com/blaster3618/ticket-managing-system/blob/07c57d94076efb0aa71a225b769e5b5aaa887930/docs/developer.md#manual-build-and-installer-qualification) depend on the 0.3.3 binary and manifest.

Stop the portal, workers and database before maintenance. To test an upgrade failure in a disposable trial, add `/MAINTAIN=upgrade /PORTAL=standard` and either `/TESTROLLBACK=1` (switch) or `/TESTSTARTUPFAIL=1` (startup). Verify the original installation after each failure. A successful upgrade ends automatic rollback protection. Uninstall retains data and recovery keys. Choose **Reconnect** under the original Windows account and select the original installation type.
