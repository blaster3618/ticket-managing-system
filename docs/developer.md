# Developer guide

[Project home](../README.md) · [All guides](README.md) · [Reporting data dictionary](data-dictionary.md) · [Maintenance](maintenance.md)

Use this guide to set up an isolated checkout, test changes, rehearse database migrations and qualify a Windows installer build.

| Task | Start here |
| --- | --- |
| Set up a development environment | [Clean checkout](#prepare-a-clean-checkout) · [Local browser](#run-the-portal-locally) |
| Reproduce a check | [Python and formatting](#run-the-isolated-checks) · [Platform checks](#check-browser-scripts-and-launchers) · [PostgreSQL and recovery](#run-a-postgresql-integration-test) |
| Change the portal or schema | [Source map](#where-to-make-changes) · [Migration rehearsal and rollback](#upgrade-an-existing-database) |
| Verify a Windows build | [Build inputs and outputs](#windows-installer-preview) · [Clean PC test](windows-preview.md) · [Installer qualification](#installer-qualification) · [Stable release contract](#stable-release-contract) |

## Prepare a clean checkout

Use Python 3.12 for portal development. Work in a separate checkout with synthetic data. Keep credentials, Docker keys, runtime folders, logs, uploads, test databases and backup archives out of Git. Never copy `.local` or `.portable` from a running installation.

```sh
git clone https://github.com/blaster3618/ticket-managing-system.git
cd ticket-managing-system
```

Create a virtual environment in the directory containing `manage.py`. Use the commands for your shell and keep that environment active for the checks below.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS or Linux**

```sh
python3.12 -m venv .venv
. .venv/bin/activate
```

## Run the isolated checks

Leave `PORTAL_TEST_POSTGRES` unset for the first run. [Test settings](../config/test_settings.py) use in-memory SQLite, fast password hashing and disabled email. The Django suite skips PostgreSQL-specific tests in this mode.

```sh
python -m pip install -r requirements.txt
python manage.py check --settings=config.test_settings
python manage.py makemigrations --check --dry-run --settings=config.test_settings
python manage.py test accounts tickets mail_integration --settings=config.test_settings
python -m unittest discover -s scripts/tests
python -m unittest config.tests.test_pilot
```

Expect no pending model changes and no test failures. For a focused run, use a dotted path such as `python manage.py test tickets.tests.test_queue_presentation --settings=config.test_settings`. Run the full application suite again before submitting changes.

The test packages live under `accounts/tests/`, `tickets/tests/`, `mail_integration/tests/`, `config/tests/` and `scripts/tests/`. Keep `config/test_settings.py` as the settings module. Docker excludes the test packages from the runtime image.

### Format and check Python

The project excludes generated migration history and limits Python lines to 120 characters. `ruff format .` rewrites files in the checkout. Skip that line for a read-only check and wrap long strings or comments manually if the line-length check still fails.

```sh
python -m pip install ruff==0.15.7
ruff format .
ruff format --check .
ruff check --select E501 .
```

### Check browser scripts and launchers

With Node.js and Docker Compose installed, test the browser scripts and validate the Compose configuration.

```sh
node --test scripts/tests/attachments.test.cjs scripts/tests/session-idle.test.cjs scripts/tests/sidebar.test.cjs
docker compose config --quiet
```

On Windows, check sign-in setup, production configuration, IIS diagnostics, native state and the portable launcher.

```powershell
powershell -NoProfile -File .\scripts\tests\test-enable-startup.ps1
powershell -NoProfile -File .\scripts\tests\test-windows-production.ps1
powershell -NoProfile -File .\scripts\tests\test-check-iis.ps1
powershell -NoProfile -File .\scripts\tests\test-native-state.ps1
powershell -NoProfile -File .\scripts\tests\test-start-portable.ps1
```

The IIS test uses synthetic site and certificate data. The portable launcher test simulates the browser, portal and Docker services. It checks Docker startup, native or Docker selection, browser opening and reuse of a running portal.

On Linux, the Python suite tests release switching in disposable directories with stubbed service commands. Check the shell script and Caddy configuration without starting services.

```sh
sh -n deploy/linux/release.sh
caddy adapt --config deploy/linux/Caddyfile.example --adapter caddyfile
```

[Portal checks](../.github/workflows/checks.yml) runs on pushes and pull requests with read-only repository access and disposable credentials. It covers SQLite, PostgreSQL, runtime and browser scripts on Linux, plus runtime and launcher checks on Windows.

## Run a PostgreSQL integration test

Use an isolated PostgreSQL server and a development role that can create test databases. Create an empty database owned by that role, for example `tickets_dev`. Set these variables only in the development shell.

| Variable | Value |
| --- | --- |
| `PGHOST` and `PGPORT` | Development host and port, for example `127.0.0.1` and `5432` |
| `PGDATABASE`, `PGUSER` and `PGPASSWORD` | Development database, role and private password |
| `PORTAL_TEST_POSTGRES` | `1` to run the test suite against PostgreSQL |

**Check the target first.** For `tickets_dev`, confirm that `test_tickets_dev` is unused. Django creates and drops its test database. Stop and investigate if it asks to delete an existing database.

```sh
python manage.py test accounts tickets mail_integration --settings=config.test_settings
```

### Include backup and recovery tests

To exercise the [backup and restore endpoints](../accounts/tests/test_database.py), set three additional variables and rerun the PostgreSQL test command.

| Variable | Value |
| --- | --- |
| `PORTAL_PG_BIN` | Directory containing matching PostgreSQL client tools |
| `PORTAL_BACKUP_AGE` | Path to the age executable |
| `PORTAL_TEST_BACKUP_KEYS` | Private temporary directory with a disposable age key pair named `test-identity.txt` and `test-recipient.txt` |

Never use installation keys. These tests use Django's test database, a temporary uploads directory and the normal maintenance lock. Unset `PORTAL_TEST_POSTGRES` to return the suite to SQLite.

## Run the portal locally

The browser server uses [application settings](../config/settings.py) and writes to the configured PostgreSQL database. Confirm that the five `PG` variables above point to an empty development database before running migrations. Set these additional variables in the same shell.

| Variable | Value |
| --- | --- |
| `DJANGO_DEBUG` | `1` for loopback-only development |
| `DJANGO_SECRET_KEY` | A fresh random secret for this checkout |
| `PRIVATE_ATTACHMENT_ROOT` | An empty private directory dedicated to this checkout |
| `PORTAL_MAIL_ENABLED` | `0` in a clean checkout with no saved mail settings |

```sh
python manage.py migrate --settings=config.settings
python manage.py createsuperuser --settings=config.settings
python manage.py runserver 127.0.0.1:8000 --settings=config.settings
```

Open [local administration](http://127.0.0.1:8000/admin/) and create test accounts. The development server alone does not run mail, deadlines or backups. To test the full supervisor, use an [isolated native installation](native-install.md) or the [portable launcher](../README.md#install-with-docker) on an isolated Docker engine. A second folder can still share the first installation's Compose volumes.

## Where to make changes

| Area | Source | Responsibility |
| --- | --- | --- |
| Accounts | [accounts/](../accounts/) | Identity, roles, customer groups, companies and account preferences |
| Cases | [Forms](../tickets/forms.py), [queries](../tickets/queries.py), [workflow](../tickets/workflow.py) and [views](../tickets/views.py) | Input validation, visibility, [case transitions](case-lifecycle.md) and HTTP actions |
| Reporting | [Export implementation](../tickets/reporting.py) and [data dictionary](data-dictionary.md) | CSV permissions, filters, column order and derived values |
| Interface | [templates/](../templates/) and [static/](../static/) | Portal pages and browser behaviour |
| Mail | [mail_integration/](../mail_integration/) | Configuration, queue, delivery, inbound review and Sent copies |
| Application | [config/](../config/) | Django settings, URLs and runtime checks |
| Startup | [launchers/](../launchers/) and [deploy/docker/](../deploy/docker/) | Native and Docker launchers run from the project root. Docker files configure the container and application startup. |
| Deployment | [Windows](../deploy/windows/), [Linux](../deploy/linux/) and [layout](../deploy/layout/) | Production services and [release management](deployment-layout.md) |
| Operations | [scripts/](../scripts/) | Worker supervision, backups, restore and Windows sign-in setup |

**Preserve the group boundary.** `accounts.Company` represents a **Group**. `accounts.Entity` represents a **Company**. A case's `company_id` identifies the group and `entity_id` must identify a company in that group. Preserve submitted labels when changing relationships. Test group summaries, conversation access, attachment access and reporting permissions separately. See [Administration](administrator.md) for role and account setup.

## Upgrade an existing database

Rehearse on a restored copy before updating a working installation. Record the application revision, case and attachment counts, company links, submitted labels, permissions and mail configuration for comparison.

### Check older records

When upgrading from `66f3d91`, run these read-only queries against the restored copy. They identify missing groups, company names that collide after trimming and rows that could become a group's parent company.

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

1. Resolve missing groups from verified case history. Never discard a case to pass a migration.
2. Review duplicate names with the data owner.
3. Check padded names and inactive matches. A case-insensitive match to the trimmed group name becomes the active parent. Extra spaces in an existing company name can block creation.

### Rehearse and verify migrations

Load the environment for the restored copy. Review `python manage.py migrate --plan`, then apply all pending migrations with `python manage.py migrate --noinput` and run `python manage.py check`.

| Migration | Change | Verify on the copy |
| --- | --- | --- |
| `accounts.0016` | Creates or reuses a parent for each group, adds uniqueness and parent protection, and installs PostgreSQL triggers | Each parent appears once and can be renamed independently |
| `tickets.0030` | Links missing company IDs to the group's parent and requires both keys | Existing links and submitted labels survive. A company from another group is rejected. |
| `accounts.0017` | Saves each user's page size, initially 30, with an allowed range of 1–500 | Sign out and back in, then test a second account |
| `accounts.0018` | Marks existing groups active and defers the PostgreSQL parent deletion check until commit | Archive and restore a group with history. Only an unused group and its companies may be deleted together. Deleting the parent alone fails. |

Moving or demoting a parent still fails immediately. Compare the restored copy with your pre-upgrade records, including attachment counts, access and mail settings. Investigate any unexplained difference before proceeding.

### Apply or roll back the update

Follow the [maintenance procedure](maintenance.md#updates). Stop writers, take a final encrypted backup and preserve its key, configuration and corresponding code revision. Docker applies migrations at startup. Native installations require manual migration before restart.

If verification fails, keep writes stopped. Restore the matching pre-upgrade backup and application revision in isolation. Check access, attachments and mail settings before switching back. Reconcile work created after the backup before resuming service.

**Rollback limits.** Reversing schema migrations leaves backfilled links and parent rows behind. Reversing `accounts.0018` also discards archive flags and reinstates the original parent guard. Record archived group IDs before a rollback and recover deleted groups from the matching backup.

## Windows installer preview

The [installer](../deploy/windows/installer/) targets Windows x64 and PostgreSQL 17. Version `1.0.0` recognizes reviewed preview manifests from 0.3.0 through 0.3.3, 0.5.0, 0.6.0 and 0.7.0 through 0.7.2. The 0.6.0 sidebar hotfix is accepted only for the pinned file and exact reviewed bytes. Earlier v1.0.0 drafts support repair and uninstall. Use the [clean PC checklist](windows-preview.md) to test real elevation, system-wide permissions, shortcuts and reboot behaviour on a disposable Windows machine. CI previews require separate release approval.

### Automatic preview builds

After both test jobs pass, pushes to `master` and branches under `ticket-portal/installer-preview/` build an unsigned preview. Pull requests run the tests only.

1. Open **Actions → Portal checks**, select the matching run and find **Artifacts**. Downloads remain available for seven days.
2. Extract the single Setup executable, `SHA256SUMS.txt` and `build-manifest.json`. The manifest identifies the repository, workflow run, build commit and reviewed application commit.
3. Compare the EXE hash with the checksum before moving it to the test PC. Keep the installer hash and payload manifest hash with each result. Different builds can share a preview version.

The workflow starts the unpacked application with disposable PostgreSQL data and tests backup and restore. It checks synthetic upgrade inputs, audits staged files, compiles Setup and scans the result. It never runs Setup, signs code, creates tags or publishes releases. Production use requires separate qualification and approval.

### Build a local preview

Use a fresh Windows clone with a short path and full Git history. Put Git, PowerShell and Python **3.11 x64** on `PATH` for the build. The build downloads pinned dependencies and rejects uncommitted changes, untracked files and previous build directories. Use a new clone if generated output already exists.

From the repository root, run [`./deploy/windows/installer/build-preview.ps1`](../deploy/windows/installer/build-preview.ps1). The three files appear under `deploy/windows/installer/work/preview/`. Keep all generated files out of Git.

Application inputs come from Git at `67136a9`. A stable version number on an unsigned draft grants no release approval. If packaged code changes, the build stops to prevent a stale preview. Review the new input tree and update the bundle, staging, installer and independent privacy pins together. The root [VERSION](../VERSION) must match the Inno version and filename. Never copy an unapproved CI digest into a release pin.

### Installer qualification

Use only synthetic data and disposable keys. Keep the original installation offline during checks. Use the matching installer for repair and uninstall.

| Test | Evidence to collect |
| --- | --- |
| [Clean installation](windows-preview.md) | Complete setup without public access or an update source. Claim the first administrator once. Follow the [handover rehearsal](maintenance.md#rehearse-and-switch) and restore a backup to an unused destination. |
| Native import | Import a stopped portal on another port. Compare source files, table contents, sequences, attachments and recovery history. Check that mail stays paused, generated local links use the new port and custom addresses survive. |
| Failed upgrade | Exercise switch and startup failures separately in trial mode. Check the original application, data, shortcuts and sign-in after each rollback. |
| Successful maintenance | Upgrade, change startup and LAN, repair a damaged file and missing shortcut, uninstall and reconnect. Verify the new encrypted backup after each operation. |

#### Run an isolated trial

1. Use a non-administrator Windows account. Copy the audited installer into a new private `work/TSS-Trial-<12 lowercase hex digits>` directory under the installer project. Redirect temporary files there. Keep the trial's Program Files, ProgramData and Shell folders inside it.
2. Run one copy at a time with `/CURRENTUSER /TRIAL=1 /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-` and `/PORT=<unused loopback port>`.
3. Before claiming the first administrator, run [`src/exercise.py`](../deploy/windows/installer/src/exercise.py) with the absolute trial path. The [earlier trial scripts](https://github.com/blaster3618/ticket-managing-system/blob/07c57d94076efb0aa71a225b769e5b5aaa887930/docs/developer.md#manual-build-and-installer-qualification) depend on the 0.3.3 binary and manifest.
4. Stop the portal, workers and database before maintenance. For a disposable upgrade trial, add `/MAINTAIN=upgrade /PORTAL=standard`. Add `/TESTROLLBACK=1` to simulate a switch failure or `/TESTSTARTUPFAIL=1` to simulate a startup failure. Verify the original installation after each failure.
5. After a successful upgrade, use `/MAINTAIN=modify /PORTAL=standard` to test settings-only verification and backup. Non-admin trials never change boot tasks, machine settings or LAN bindings. Use the [optional LAN and boot test](windows-preview.md#optional-lan-and-boot-test) for those checks. Uninstall retains data and recovery keys. Choose **Reinstall using existing data** under the original Windows account and select the original installation type.

### Stable release contract

[Administrator update checks](maintenance.md#check-for-a-release) use the public GitHub latest release endpoint. Only a published, stable tag in the form `vX.Y.Z` is eligible. Release notes display as plain text. The signed manifest authenticates the installer independently of those notes. The preview workflow cannot publish releases or generate approval signatures.

Attach the final Windows x64 installer, `SHA256SUMS.txt`, `release-manifest.json` and `release-manifest.sig` to the draft. [Verify the downloaded copies](maintenance.md#verify-the-windows-release) and obtain approval before publishing. Any change to the installer requires a new checksum, manifest and offline signature. The UTF-8 JSON object must contain exactly five fields.

| Field | Required value |
| --- | --- |
| `repository` | The configured GitHub `owner/repository`, including case |
| `version` | Stable `X.Y.Z` matching the tag and the release's `VERSION` |
| `file` | `TicketSupportSetup-X.Y.Z-x64.exe` |
| `size` | Integer byte count, at most 256 MiB |
| `sha256` | SHA-256 of the final installer as 64 lowercase hexadecimal digits |

The signature file contains the base64 Ed25519 signature over the exact manifest bytes, including any final newline. Keep the private signing key off the portal and outside the repository. Distribute the public key through a separately trusted channel.

The portal verifies the manifest on each download, requires the same approved file and streams only verified bytes. The shared update cache under the runtime log directory is disposable. Changing the repository or key invalidates it.
