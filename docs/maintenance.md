# Maintenance and handover

[Project home](../README.md) · [All guides](README.md) · [Administrator guide](administrator.md) · [Production operations](production.md)

Use this guide to operate, protect or move an existing portal. [Identify the installation](README.md#identify-an-existing-installation) first. For production services, use the operating and upgrade procedures for [Windows and IIS](windows-production.md#daily-operation) or [Linux and systemd](linux-production.md#operation-and-recovery).

| I need to… | Start here |
| --- | --- |
| Keep the portal available | [Routine checks](#routine-checks) · [Start or stop](../README.md#start-or-stop-an-existing-installation) · [Troubleshooting](#troubleshooting) |
| Connect a device or change startup | [Network access](#network-access) · [Windows sign-in task](#windows-sign-in-task) |
| Find the correct data and tools | [Windows data folders](#separate-windows-data) · [Maintenance terminal](#windows-maintenance-terminal) · [Logs](#logs-and-diagnostics) |
| Help a user or diagnose email | [Account access](#account-access) · [Email](#email) · [Delivery retries](#delivery-timing-and-retries) · [Pause email](#pause-email) |
| Protect or recover records | [Choose a backup or recovery procedure](#backups) · [Windows restore](#windows-restore) · [Docker transfer](#docker-transfer) |
| Change the software | [Check for a release](#check-for-a-release) · [Choose an update procedure](#updates) · [Verify the result](#after-the-update) |
| Change the host or operator | [Handover](#handover) · [Rehearse and switch](#rehearse-and-switch) · [Recover from a failed change](#if-a-move-or-upgrade-fails) |

Run native and Docker commands from the correct project folder. Replace example paths with your own. Stop at the first error. Keep passwords, private keys, setup codes and unredacted logs out of screenshots, tickets and shared handover records.

## Routine checks

| When | Action |
| --- | --- |
| During use | Keep the host running. Check the latest worker activity and available disk space. |
| With email enabled | Check **Settings → Workspace → Email** for failed or uncertain deliveries, inbox review and Sent synchronisation. |
| Weekly | Verify the date and checksum metadata of the latest successful backup. Copy it off the host and keep its key separately. |
| Before an update | Stop writers, take a final backup and preserve the matching source and private configuration. |
| Periodically | Restore into an isolated database and file directory. Review account permissions and deactivate unused accounts. |

Use [case statuses](case-lifecycle.md) and the [reporting dictionary](data-dictionary.md) to interpret exports. A CSV or transcript covers only selected records. Use a full backup for recovery.

## Troubleshooting

Record the failure time, host, address and action. Check for an existing launcher before starting another. Keep the relevant logs private and redact sensitive details before sharing an error.

| Symptom | First check |
| --- | --- |
| Portal opens with no expected cases | Stop writes. Check the address, [installation type](README.md#identify-an-existing-installation), database name and [data pointer](#separate-windows-data) before creating accounts or restoring anything. |
| An administrator cannot sign in | Follow [account recovery](#account-access). |
| Native setup is missing | Follow the [native installation guide](native-install.md) in the project folder. |
| PostgreSQL is unavailable | Check the service, host, port and [database login](native-install.md#2-create-a-database-for-the-portal). |
| Docker cannot connect | Start the Linux engine and wait for `docker info` to report a server. |
| Port is busy or another device cannot connect | Check [network access](#network-access), the current LAN address, firewall and Wi-Fi client isolation. |
| Backup identity is missing | Restore the matching key and recipient files. A directory named `backup-recipient.txt` is invalid. |
| Pending migrations | Stop and follow the [update procedure](#updates). |
| Mail or automatic closure is delayed | Check **Settings → Workspace → Email** for worker health. For closure, check **Solution proposed** and its deadline. |
| Backup is missing | Verify free space, the last successful archive date and `backup.log`. |
| Restore controls are missing | Confirm superuser access and use the host’s loopback address or HTTPS. Review [restore requirements](#restore-through-the-portal). |
| Upgrade or move failed | [Keep both copies intact and decide how to recover](#if-a-move-or-upgrade-fails). |

### Logs and diagnostics

Start with the log for the affected launch and the time you recorded. Keep the original files intact.

#### Find the right log

- With [separate Windows data](#separate-windows-data), look in `Logs` for `launcher-*.log`, `postgres.log` and dated runtime folders. Other native installations use `.local/logs` and the PostgreSQL service log or `.local/postgres.log`. Read the latest runtime's `supervisor.log`, `web.log`, `mail.log` and `backup.log`.
- For Docker, run `docker compose ps` and `docker compose logs --tail 100 app db`. List runtime logs with `docker compose exec app ls -lt /app/.local/logs`. Copy a selected folder to an unused destination with `docker compose cp app:/app/.local/logs/LOG_FOLDER ./diagnostic-logs`.

#### Read rotated logs

Each supervisor launch creates a dated directory under the log folder. Production uses `PORTAL_STATE_DIR/logs`. The supervisor limits each of `mail.log`, `web.log`, `backup.log`, `preflight.log` and `supervisor.log` to 1 MiB plus three previous files. Read `.3`, `.2`, `.1` and then the current file in chronological order. A line can span two files. These limits apply per launch and exclude operating system, database and launcher logs.

If a log cannot be written or rotated, the supervisor keeps reading worker output and retries on the next block. Output lost during the outage cannot be recovered. Check `supervisor.log` for the affected filename, error number and recovery message. If that file is also unavailable, check the supervisor console or service journal. Check free space, permissions and file locks, then confirm that logging resumes and the mail heartbeat advances. A disk failure can still prevent database or attachment writes.

#### Inspect the database and clean up

- For authorised database inspection, load the maintenance environment and make `psql` available on PATH. On Windows run `& $python manage.py dbshell`. Begin with `BEGIN READ ONLY;` and finish with `ROLLBACK;` and `\q`. Direct database access bypasses portal permissions.
- The recurring worker clears expired sessions and checks attachments on its first available cycle and daily thereafter, even when automatic email is disabled. It removes unreferenced upload files older than 24 hours and marks interrupted pending uploads older than 24 hours as failed. An attachment record protects its file. The manual commands are `manage.py clearsessions` and `manage.py cleanup_attachments`.
- The local launcher checks dated runtime log directories at startup and daily. It removes recognized, inactive runs older than 30 days. It preserves current or recently written files, links and unfamiliar contents. Host, container and system service logs still follow the host's retention policy.
- Keep [tests and migrations](developer.md) with the source. Preserve recovery material under `.local/migrations`, operational logs needed for investigation and all active configuration. Older launch directories remain until an operator archives or removes them. Keep completed diagnostic exports private.

## Network access

[Start or stop the portal](../README.md#start-or-stop-an-existing-installation) on the host. Closing the browser leaves the portal running. Native launchers stop with Ctrl+C and leave PostgreSQL running. Docker containers continue after the launcher terminal closes.

| Host | Trusted LAN access | Other port |
| --- | --- | --- |
| Windows Setup v1.0.0 | **Modify installation → Change startup and network access**. Choose a [reserved private address](../README.md#use-a-fixed-ip-on-a-trusted-lan). | Setup saves the port chosen during installation. |
| Native Windows | `launchers\start-local.bat` enables the LAN. Run `.\launchers\start-local.ps1` for host-only access. | `powershell -File .\launchers\start-local.ps1 -Lan -Port 18080` |
| Native macOS or Linux | Replace the example with the host address in `PORTAL_LAN_HOST=192.168.1.20 sh ./launchers/start-local.sh`. | The launcher uses port 8080. |
| Docker on Windows | Run `.\launchers\start-portable.bat -Lan` with the Linux engine running. | Set `$env:PORTAL_PORT = '18080'` in PowerShell before running the launcher. |
| Docker on macOS or Linux | Run `sh ./launchers/start-portable.sh --lan`. | Use `PORTAL_PORT=18080 sh ./launchers/start-portable.sh --lan`. |

Docker publishes the web port to this computer only by default. To switch modes, run `docker compose down` in the same project folder, keep the volumes and restart with or without the LAN option. Existing Docker LAN users must include the option after updating. Reopening an already running portal leaves its network settings unchanged.

The native and Docker LAN options listen on all IPv4 interfaces. Use the printed address on other devices and repeat any port override after a restart. [Windows Setup](../README.md#install-with-windows-setup) defaults to loopback and can also listen on one selected private IPv4 address. Restrict the web port to the trusted subnet with the host firewall. Keep PostgreSQL private. For internet access, set up [production HTTPS](production.md) separately and review the address used by email links.

The supervisor prevents duplicate launches for the same database and mode. It restarts failed workers after delays of 5–60 seconds and stops its child processes on exit. Email, deadline processing and scheduled backups stop when the runtime stops. The launchers do not register an operating-system service.

## Windows sign-in task

On a native Windows host, [automatic startup](native-install.md#optional-windows-startup) is optional. Press **Win + R**, enter `taskschd.msc` and open **Task Scheduler Library → Ticket Support System - Start at sign-in**. Check **Actions** to confirm the project folder and port.

| Goal | Action |
| --- | --- |
| Start now | Choose **Run**. Check the portal and the latest [launcher log](#logs-and-diagnostics). |
| Stop this session | Choose **End**. Confirm the web and worker processes have stopped before maintenance. |
| Return to manual startup | Choose **Disable**. If it is running, also choose **End**. |
| Resume automatic startup | Choose **Enable**. Choose **Run** to start before the next sign-in. |
| Move the folder or change LAN access or port | Check the task points to this installation, end it, delete that task and repeat [setup](native-install.md#optional-windows-startup) from the new location. |

The task runs under the selected Windows account with normal permissions. It waits 30 seconds after sign-in, ignores duplicate starts and retries a failed launch up to three times at one-minute intervals. Locking the screen leaves it running. Signing out ends the session. Keep the host awake and signed in for LAN access, mail, deadlines and backups.

## Separate Windows data

On a migrated native host, `.local/state-dir.txt` in the project folder points to the protected data folder, typically `C:\ProgramData\Ticket Support System`. For an installer-managed copy, look under `Application\.local\state-dir.txt` in the correct installation folder. An imported copy has its own data folder. Keep this pointer, the runtime binaries and the virtual environment when updating the application. Keep write access to the data folder limited to trusted operators and the account running the portal. The configuration contains secrets and PowerShell scripts.

| Data folder | Contents |
| --- | --- |
| `Database` and `Attachments` | Bundled PostgreSQL data and private uploads. Stop PostgreSQL before copying its data directory. |
| `Configuration` | Native environment files, saved mail settings, optional default portal logo and startup preference |
| `Recovery` | Native recovery key, public recipient and any retained original files |
| `Backups` and `Logs` | Encrypted backups, launcher, worker and PostgreSQL logs |
| `Docker`, if configured | Separate Docker environment and keys. Database, attachments and runtime remain in Docker volumes. |

For this layout, use these paths wherever this guide refers to the older project-local folders. The ignored project `.env` points Compose to the Docker folder through `PORTAL_PORTABLE_DIR`. Preserve it when replacing the code. The native and Docker keys belong to separate installations. Back them up securely off the host.

If a pointer or data folder goes missing, stop and recover the original path and contents before launching. Never initialise a new database or generate replacement keys as a repair. A retained pre-move copy only includes work up to the move. Preserve newer work before any rollback.

## Windows maintenance terminal

Prepare this session before using the Windows backup, restore or account recovery commands. This procedure is for native and installer-managed portals. Docker commands run through Compose.

### Load the private environment

Open a new, non-administrator PowerShell window in the trusted folder containing `Launchers`. For Windows Setup, choose the correct standard or imported folder under `Program Files`. For a manual installation, start in the project folder. If a legacy installation keeps its only environment under `.local/user-runtime`, use the matching runtime and environment for that installation. The commands below assume the standard paths. Load only your own installation's settings and close this window when finished.

```powershell
$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path
$launcher = Join-Path $root 'Launchers/start-local.ps1'
. (Join-Path $root 'Launchers/native-state.ps1')
$packaged = Test-Path -LiteralPath (Join-Path $root 'Application/manage.py') -PathType Leaf
if ($packaged) { Set-Location -LiteralPath (Join-Path $root 'Application') }
$state = Get-NativeStateDirectory -ProjectRoot (Get-Location).Path
if ($packaged -and !$state) { throw 'Restore the original data pointer before continuing.' }
$config = if ($state) { Join-Path $state 'Configuration' } else { '.local' }
. (Join-Path $config 'dev-env.ps1')
foreach ($name in 'mail-env.ps1','backup-env.ps1') {
    $file = Join-Path $config $name
    if (Test-Path -LiteralPath $file) { . $file }
}
$env:DJANGO_SETTINGS_MODULE = 'config.pilot'
if ($state) {
    $env:PORTAL_NATIVE_STATE_DIR = $state
    $env:PRIVATE_ATTACHMENT_ROOT = Join-Path $state 'Attachments'
} else {
    $env:PRIVATE_ATTACHMENT_ROOT = Join-Path (Get-Location).Path 'private-attachments'
}
if ($packaged) {
    $runtime = Join-Path $root 'Runtime'
    $python = Join-Path $runtime 'Python/python.exe'
    $env:PORTAL_PG_BIN = Join-Path $runtime 'PostgreSQL/bin'
    $env:PORTAL_BACKUP_AGE = Join-Path $runtime 'Tools/age/age.exe'
    $env:PORTAL_BACKUP_RECIPIENTS = Join-Path $state 'Recovery/backup-recipient.txt'
    $env:PYTHONDONTWRITEBYTECODE = '1'
} else {
    $runtime = $root
    $python = Join-Path $root '.venv/Scripts/python.exe'
}
$pgBin = if ($env:PORTAL_PG_BIN) { $env:PORTAL_PG_BIN } else { '.local/pgsql/bin' }
$age = if ($env:PORTAL_BACKUP_AGE) { $env:PORTAL_BACKUP_AGE } else { '.local/tools/age/age/age.exe' }
```

### Check the database and attachments

If you use a separate PostgreSQL service, start it first. The bundled launcher can start its own database. Check dependencies without starting portal workers and confirm the database and upload directory without printing passwords.

```powershell
powershell -NoProfile -File $launcher -CheckOnly
if ($LASTEXITCODE) { throw 'Resolve the launcher check before continuing.' }
& $python manage.py shell -c "from django.conf import settings; d=settings.DATABASES['default']; print(d['HOST'], d['PORT'], d['NAME']); print(settings.PRIVATE_ATTACHMENT_ROOT)"
```

Match the printed host, port, database name and attachment path to your installation record. **Stop if any path or database is unexpected.** Keep this window open for commands that use `$python`, `$runtime`, `$config`, `$pgBin` or `$age`.

For native macOS and Linux installations, load `. ./.local/dev-env.sh` in the project directory and call `.venv/bin/python`.

## Account access

Follow the [administrator guide](administrator.md) to set up groups, companies, accounts and roles. A verified case contact has no automatic right to sign in. Changing an assigned group affects new submissions and available summaries. Existing cases retain their recorded group, company and requester.

### Recover a known account

Use **Forgot password** when mail is available. The portal has no universal administrator password. If no administrator can sign in, an authorised operator can reset a known account with one of these commands.

| Installation | Reset command |
| --- | --- |
| Windows, after loading the [maintenance environment](#windows-maintenance-terminal) | `& $python manage.py changepassword YOUR_ADMIN_USERNAME` |
| macOS or Linux, after loading the native environment | `.venv/bin/python manage.py changepassword YOUR_ADMIN_USERNAME` |
| Docker | `docker compose exec app python manage.py changepassword YOUR_ADMIN_USERNAME` |

The command prompts privately. It leaves the role and active state unchanged. Use `createsuperuser` for the first administrator of an empty installation.

### Change a password or email address

Signed-in users must enter their current password to change their password or primary email. At first sign-in, enter the temporary password again. New passwords need at least eight characters and matching confirmation. Other profile edits, including username changes, do not require a password. Users who have forgotten their password can use the sign-in page's reset link.

- **Profile email changes** require confirmation from the new mailbox while signed in to the same account. Alerts go to the old address on request and completion. Those alerts contain no verification token.
- **Administrators** use their own profile for personal email changes. When an administrator changes another user's email, it takes effect directly. The new address needs verification. The old address receives an alert when email is enabled.
- **Case notifications** follow a confirmed change for matching primary To addresses and pending or failed notifications. Other case contacts and Cc addresses stay unchanged. Queued welcome messages and assigned-owner notifications also follow the change. Check uncertain deliveries before retrying. Sent and in-flight messages cannot be recalled.

## Backups

Choose the procedure by what you need to keep running and where the recovered records should go.

| Goal | Procedure | What changes |
| --- | --- | --- |
| Protect the current installation | [Save and download in the browser](#check-and-save-through-the-portal) or [use the command line](#take-a-manual-backup) | Creates an encrypted archive. A running portal can pause briefly. |
| Replace records in a working portal | [Restore through the portal](#restore-through-the-portal) | Replaces the active records and signs everyone out. |
| Test recovery or rebuild without touching the original | [Windows restore](#windows-restore) or [Docker transfer](#docker-transfer) | Writes a new database and file set. Stop at **Verified isolated restore** for a rehearsal. |
| Recover a managed production service | [Production rebuild checks](production.md#rebuild-and-release-checks) and the relevant platform guide | Uses the approved release, private settings, data and restore plan for that host. |

A full backup contains the database, private uploads, saved portal mail settings when present and a verification manifest. Preserve the release, host configuration and recovery key separately. Exports cannot rebuild the portal.

Group photos are in the database. The [default portal logo](administrator.md#set-the-default-portal-logo) belongs to the host configuration and stays in place during a database restore. Preserve `portal-logo.png` separately or upload it again on a new host. Look in `Configuration` under separate Windows data, `.local` for project-local installs, `/app/.local` in the Docker runtime volume or the production state directory.

### Check and save through the portal

Sign in as a superuser and open **Settings → System → Database and backups**. **Check again** reads the connected PostgreSQL database name, database size and total case and user counts. The page lists completed backups whose checksums match their completion records. A checksum confirms the archive is unchanged. Test recovery on a separate installation to confirm that your key works.

1. Choose **Back up now** to save an encrypted copy on the host. Wait for the success message. While a backup or restore runs, the portal can briefly be unavailable.
2. Choose **Download** beside the desired date. Save this `.age` file off the host. Keep the original recovery key below in a separate secure location. The browser restore needs the archive and the matching key. The host also keeps a `.json` checksum record for managed copies.
3. Check the latest date, size and **Checksum verified** status weekly. If an expected backup is missing, check disk space and the [backup log](#logs-and-diagnostics). Preserve private configuration separately when moving computers.

#### Schedule and retention

The running service backs up every seven days and starts immediately if overdue. It retains the latest ten successful managed backups per database, including manual and safety backups. It removes older archive and metadata pairs only after success. Failures retry hourly and preserve earlier copies. Changes after the latest successful backup could be lost if the host fails.

#### Find the matching key

| Installation | Private key | Backup location |
| --- | --- | --- |
| Native or installer-managed with [separate Windows data](#separate-windows-data) | `Recovery/backup-identity.txt` under the data folder | Database-specific folder under `Backups/weekly` in the same data folder |
| Native with project-local settings | `.local/stage6/backup-identity.txt` by default | Database-specific folder under `.local/backups/weekly` |
| Docker | `Docker/backup-identity.txt` under the separate data folder or `.portable/backup-identity.txt` on the host | Database-specific folder under `/app/.local/backups/weekly` in the runtime volume |
| Windows or Linux production | The designated custodian holds `backup-identity.txt` off the host | Database-specific folder under `backups/weekly` in the configured production state directory |

Retain the matching `backup-recipient.txt` and any overrides. The private key must match the recipient used when the archive was created. A replacement key cannot decrypt older archives. A public recipient file alone cannot restore data.

### Restore through the portal

> [!WARNING]
> **This replaces the active portal’s records.** Accounts, passwords, permissions, cases and database settings return to their saved state. Schedule downtime, stop new work and manual database changes, and download a current backup before continuing.

Use a trusted archive from the same application version and a dedicated portal database. Have the matching key, the current superuser password and a working administrator login from the backup date ready. Restore controls are hidden over ordinary LAN HTTP.

1. Open the portal on the host at [127.0.0.1](http://127.0.0.1:8080/) or use HTTPS. Sign in as a superuser and go to **Settings → System → Database and backups**.
2. Choose **Restore** beside a saved backup, or **Restore from file** to select a previously downloaded `.age` archive. For a new computer, first set up a separate installation and its first administrator. Keep the original portal offline during a move.
3. Select the matching original `backup-identity.txt`, enter your **current** administrator password and type `RESTORE`. Choose **Restore database** once and wait. The portal takes a safety backup before replacing records, checks the restored tables and attachments, and signs everyone out on success.
4. Sign in with the **restored** administrator credentials. Check the counts, roles, recent cases and an attachment. The portal keeps the current host’s mail credentials and switches automatic email off. Review **Settings → Workspace → Email**, especially queued messages, before enabling it again. Save a new backup after verification.

#### If recovery fails or must be reversed

If necessary, restore the safety backup using the key for the destination host. A safety backup counts towards the ten-copy limit. Newer uploads remain in private storage and can appear in later full backups even if their records were rolled back. Keep all copies private.

If the portal cannot start, no administrator can sign in, the current files cannot pass a safety backup, or the archive exceeds the server’s upload limit, use an isolated recovery installation. See [Windows restore](#windows-restore) or [Docker transfer](#docker-transfer). Use separate volumes for a rehearsal. Two clones on the same Docker engine can share storage.

### Take a manual backup

Stop manual SQL changes, migrations and reset scripts. For an update or move, stop the portal and workers first, leaving PostgreSQL running. Use the [stopped-app instructions](#docker-installations) for Docker in that case. The backup coordinates with the portal and can briefly return a maintenance response. Confirm that it prints the encrypted `.age` archive path. Keep the matching `.json` checksum and completion record. Filenames use UTC.

**Windows** — prepare the [maintenance terminal](#windows-maintenance-terminal) first.

```powershell
& $python scripts/weekly_backup.py --runtime $runtime --check-config
if ($LASTEXITCODE) { throw 'Resolve the backup configuration error before continuing.' }
& $python scripts/weekly_backup.py --runtime $runtime
```

**macOS and Linux**

```sh
. ./.local/dev-env.sh
.venv/bin/python scripts/weekly_backup.py --runtime . --check-config
.venv/bin/python scripts/weekly_backup.py --runtime .
```

**Docker with the app running** — run the backup inside the container, then copy the archive and matching metadata out. Substitute the actual directory and filenames. Use unused destination names in a private folder and move the pair to secure storage outside the project.

```sh
docker compose exec app python scripts/weekly_backup.py --runtime /app
docker compose cp app:/app/.local/backups/weekly/DIRECTORY/ARCHIVE.age ./transfer.age
docker compose cp app:/app/.local/backups/weekly/DIRECTORY/ARCHIVE.json ./transfer.json
```

## Windows restore

Use a **new database and new upload directory**. Never copy a running PostgreSQL data directory between computers. For a rehearsal, keep the restored workers stopped. For a real switch, stop the source writers, leave PostgreSQL running and take a final backup.

### Restore into an isolated database

Prepare the [destination maintenance terminal](#windows-maintenance-terminal). Confirm that `$age` and `$pgBin` point to the destination's tools. Use a database account authorised to create the new database.

Use the correct backup and identity paths. The target directory must not exist and the database name must start with `support_restore_` or `support_pilot_`.

```powershell
$restored = if ($state) { Join-Path $state 'Recovery/restored-files-01' } else { '.local/restored-files-01' }
& $python scripts/recovery.py --age $age --pg-bin $pgBin restore --backup 'D:\SecureTransfer\backup.age' --identity 'D:\SecureKeys\backup-identity.txt' --database support_restore_recovery_01 --files $restored
```

Require **Verified isolated restore**. Preserve failed attempts for investigation and use new target names when retrying. Recovered mail settings, when present, are written beside the restored directory as `DATABASE-mail-settings.json` and remain inactive.

**Stop here for a rehearsal.** Keep the original portal pointed at its own files and database.

### Switch to the verified Windows copy

For an approved switch, keep all writers stopped.

1. Preserve the original database, private configuration and uploads together in a protected rollback location.
2. Put the complete verified file set in the directory specified by `$env:PRIVATE_ATTACHMENT_ROOT`. Keep it separate from the old uploads.
3. In the maintenance terminal's `$config` folder, point `PGDATABASE` in `dev-env.ps1` at the new database. Retain the appropriate destination credentials. Changing the Django secret can invalidate sessions and links.
4. Set `$env:PORTAL_MAIL_PAUSED = '1'` in `mail-env.ps1` in that folder. If restoring the mail configuration, preserve the current file privately and copy the recovered settings to `mail-settings.json` in the same folder.
5. Reload the maintenance environment and repeat its launcher check. Start the portal, verify the accounts, roles, cases and attachment permissions, then take a fresh backup.
6. Keep the old system offline. Review pending messages for deliveries that may already have occurred. Remove the pause from the environment file and terminal, then restart when safe. Keep the previous data until acceptance and reconcile later work before any rollback.

## Docker transfer

### Isolate the destination

**Two clones on one Docker engine can share the same volumes.** The default Compose project name is `aureus-portal`. Prefer a separate test host. If sharing an engine, confirm a distinct Compose project name, database, attachments and runtime volumes, configuration directory and web port before launching. Keep those selections for every command. Use `docker compose ps` to confirm which project you are operating.

1. Use the matching release on the destination. Complete [Docker startup](../README.md#install-with-docker) with separate storage. For a final move, stop all source writers, take a [final encrypted backup](#docker-installations) and keep the source intact and offline.
2. Run `docker compose stop app` at the destination. Leave its database running. Stop manual SQL changes and migrations.
3. In a private `.portable/transfer` folder on the destination, place the archive as `backup.age` and the matching private key as `identity.txt`. Keep this temporary folder accessible only to the operator. Use unused target names.
4. Run the following command from the destination project. The transfer folder is mounted read-only.

```sh
docker compose run --rm --no-deps -v ./.portable/transfer:/transfer:ro app python scripts/recovery.py --age /usr/bin/age --pg-bin /usr/lib/postgresql/17/bin restore --backup /transfer/backup.age --identity /transfer/identity.txt --database support_restore_move --files /app/.local/restored-move-files
```

Wait for **Verified isolated restore**. Secure the original key separately and remove the temporary transfer identity. **Stop here for a rehearsal.**

### Switch to the verified Docker copy

For a real switch, preserve the destination’s original `portal.env`. Find it under `.portable` by default or in the directory selected by `PORTAL_PORTABLE_DIR`, such as `Docker` under [separate Windows data](#separate-windows-data). Update these values in that file. Leave `POSTGRES_DB` unchanged.

```ini
PGDATABASE=support_restore_move
PRIVATE_ATTACHMENT_ROOT=/app/.local/restored-move-files
PORTAL_MAIL_PAUSED=1
```

If recovery produced mail settings, preserve the current `/app/.local/mail-settings.json` privately and copy `/app/.local/support_restore_move-mail-settings.json` to that path inside the runtime volume. Run `docker compose up -d app`. Verify users, cases, files and permissions. Review restored outgoing mail before removing the pause and running `docker compose up -d app` again.

Take a fresh backup. Secure both private keys for their respective archives. The restored uploads are in the persistent runtime volume. To roll back, stop the destination first, restore its prior configuration or return to the intact source, and reconcile new work before switching.

## Updates

| Installation | Procedure |
| --- | --- |
| Installed Windows application | [Installer maintenance](#installer-managed-windows-portal) and [approved upgrades](#apply-an-approved-installer-upgrade) |
| Native source installation | [Prepare a manual update](#prepare-a-manual-update), then [update Python and the database](#native-installations) |
| Docker Compose | [Prepare a manual update](#prepare-a-manual-update), then [preserve volumes and rebuild](#docker-installations) |
| Production host | [Windows update and rollback](windows-production.md#update-and-rollback) or [Linux release switch](linux-production.md#update-a-compatible-release) |

### Check for a release

An active superuser can open **Settings → System → Software updates** to see the running version, latest stable release, notes and last successful check. The Settings badge appears when a newer release is available. **Check for updates** refreshes the result manually. A failed check keeps the last successful result visible and pauses downloads. The portal never starts an installer.

The server operator sets the following values in the private deployment environment. For native Windows, use literal `$env:NAME = 'value'` lines in `.local\dev-env.ps1` or `Configuration\dev-env.ps1` for separate data. On native macOS or Linux, use `.local/dev-env.sh`. Docker uses the private `portal.env` and production uses the private service environment file. Restart the portal and worker after a change.

| Setting | Purpose |
| --- | --- |
| `PORTAL_UPDATE_REPOSITORY` | Public GitHub `owner/repository` approved by the operator. Leave empty to disable all checks. |
| `PORTAL_UPDATE_AUTOMATIC` | Defaults to `1` for daily checks by the existing background worker. Use `0` for manual checks only. |
| `PORTAL_UPDATE_PUBLIC_KEY` | Base64 of the approved 32-byte Ed25519 public key. Obtain it independently from the release owner. An empty value allows notifications only. Never put a private key or GitHub token here. |

Only the configured public repository and its release assets are requested. The checker sends no case data, portal credentials or local version. Private repositories require a separate public distribution repository or offline delivery. A change of operator or repository requires explicit approval of the source and key. A new native import preserves an automatic-check opt-out and requires fresh source and key configuration.

For this project use `blaster3618/ticket-managing-system` as the repository. Set `PORTAL_UPDATE_PUBLIC_KEY` to the single base64 line from the independently trusted public key. Restart the portal and worker, then select **Check for updates**. Only a published stable release newer than your installed version offers a download. Replacing a v1.0.0 draft with the final v1.0.0 installer requires **Repair**.

### Verify the Windows release

**Existing installation.** When the portal has the trusted public key, use [Download installer](#apply-an-approved-installer-upgrade) on the server over loopback or HTTPS. It verifies the signature, file size and SHA-256 before serving the installer.

**First installation or offline transfer.** Obtain the four [v1.0.0 release files](../README.md#install-with-windows-setup). Get the Ed25519 public key through a separate trusted channel and save its base64 line as `release-public-key.txt` beside them. Keep the manifest byte-for-byte intact. Opening and saving it in a text editor can change its signature input.

On a trusted computer with Python 3.11 or newer and the `cryptography` package installed, open PowerShell in that folder. This check reads the files without running the installer.

```powershell
@'
import base64, hashlib, json
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

def decoded(filename):
    return base64.b64decode(Path(filename).read_bytes().strip(), validate=True)

raw = Path("release-manifest.json").read_bytes()
key = Ed25519PublicKey.from_public_bytes(decoded("release-public-key.txt"))
key.verify(decoded("release-manifest.sig"), raw)
file = Path("TicketSupportSetup-1.0.0-x64.exe")
with file.open("rb") as stream:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
expected = dict(repository="blaster3618/ticket-managing-system", version="1.0.0",
                file=file.name, size=file.stat().st_size, sha256=digest)
if json.loads(raw) != expected:
    raise SystemExit("Installer or release details do not match the signed manifest.")
if Path("SHA256SUMS.txt").read_text("ascii").strip() != digest + "  " + file.name:
    raise SystemExit("Checksum file does not match.")
print("Verified v1.0.0", digest)
'@ | py -3 -I -
if ($LASTEXITCODE -ne 0) { throw 'Verification failed. Stop before running Setup.' }
```

Proceed only after **Verified v1.0.0** appears. After copying to another PC, compare `Get-FileHash -Algorithm SHA256 -LiteralPath .\TicketSupportSetup-1.0.0-x64.exe` there with the verified digest. If you lack a trusted key or verification environment, obtain the approved SHA-256 directly from the release owner through an independent channel. Stop on any mismatch. The manifest signature authenticates the installer digest. Windows may still show an unknown publisher because the EXE has no Authenticode signature.

### Installer-managed Windows portal

Before changing a working installation, rehearse [repair, uninstall and reconnection](windows-preview.md#6-test-repair-removal-and-reconnection) on a disposable machine with fictional data. Keep a verified backup and its recovery key in separate safe locations.

Setup recommends an operation based on what it finds. Verify the selected portal and data path before proceeding. New installations start manually on this computer. **Modify installation > Change startup and network access** lets you choose [manual, sign-in or boot startup](../README.md#choose-when-windows-starts-the-portal) independently of [trusted LAN access](../README.md#use-a-fixed-ip-on-a-trusted-lan). Use the matching Setup version and the original Windows account. Settings changes verify the installed files and save an encrypted backup without replacing the application or its rollback copy. Upgrade and repair preserve startup and LAN choices. Reinstallation and migration start with manual, local access.

| What Setup detects | Recommended operation |
| --- | --- |
| No portal or retained data | Install a portal > Install a new portal |
| Supported manual portal in a recognized location | Migrate an existing portal (PostgreSQL 17) |
| Older installer-managed version | Modify installation > Upgrade an existing installation |
| Same installer-managed version | Modify installation > Repair the current installation |
| Uninstalled portal with its data still in place | Install a portal > Reinstall using existing data |

If a failed installation left only a recognized `- Previous` application copy, Setup checks its data pointer before you install. It keeps that copy under `- Previous - Preserved` with a timestamp. If you expect tickets and Setup offers a new portal, stop and locate the original data or a verified backup first. A new portal starts empty. Never delete a data folder to dismiss a warning.

A desktop project with only development files in `.local` can stay in place. Setup checks for native database and configuration markers, portable installations and existing data destinations before copying application files. If it cannot identify a previous copy or finds incomplete data, preserve the folders and check the original installation path.

For maintenance, save work and select **Stop portal and workers** on the portal location page. It checks process ownership, stops the selected portal and its workers, then requests a controlled PostgreSQL shutdown. Let any backup or restore finish first. If Setup cannot identify the processes, stop that installation manually and retry. Never delete the PostgreSQL PID file.

After a successful upgrade, Setup retains the just-replaced installation in `- Previous`. It removes older timestamped rollback folders only after checking ownership, file hashes and the data path. Preserve any modified or unfamiliar folders that Setup flags for review. A rollback copy contains application files. Recovery also needs a verified database backup and its key.

To remove the software, use **Uninstall Ticket Support System** in the Start menu or **Modify installation > Uninstall and keep all data** in Setup. Setup removes its own boot task and shortcuts. Remove any firewall rule you added for this portal. Keep the original Setup file available for the shortcut. If moved, locate the same verified build when prompted. The database, attachments, configuration, recovery keys and backups stay in place.

#### Import a native portal

**Migrate an existing portal (PostgreSQL 17)** requires a stopped, compatible PostgreSQL 17 installation with `.local/state-dir.txt`. Stop PostgreSQL after the final backup. Import leaves email and startup paused. Use [Docker transfer](#docker-transfer) for Docker. Setup cannot import an external database or apply schema migrations during an upgrade.

Compare `import-check.json` in the imported data folder with the source counts. Check the administrator login in a private browser window. Native import copies existing sessions, so a browser that is already signed in can mask a login problem. Review active accounts before opening access. The generated local URL follows the new port. Custom addresses and saved email settings are preserved.

#### Reconnect retained data

After uninstalling, choose **Reinstall using existing data** under the original Windows account. Select the original installation type. If you moved or renamed the data, use **Browse for existing data** to select its complete private folder on a fixed local drive. Include the database, configuration, attachments, recovery keys and uninstall backup. Setup rejects linked paths and a folder already used by another portal.

Before reconnecting, compare the database location, company count, ticket count and last backup date (UTC) with your records. Choose **No** if anything looks wrong. When you approve, Setup reconnects the existing data. It creates a new backup of that data. It does not restore or validate the contents of the earlier uninstall archive. If the data folder is lost or damaged, follow [Windows restore](#windows-restore) with a known good archive and its matching key.

#### Apply an approved installer upgrade

These steps require an approved release. Unsigned CI previews are ineligible for portal downloads.

1. Review the notes and verify a current encrypted backup and a separate copy of the recovery key. Use HTTPS or open the portal on the server at `127.0.0.1`.
2. Choose **Download installer**. The portal checks the signed release manifest again and verifies the file size and SHA-256 before returning the file. For an offline transfer, download the named file on a connected computer. On the server run `Get-FileHash -Algorithm SHA256 -LiteralPath 'path-to-installer.exe'` and compare it with the verified checksum under **Offline download and verification**. If no trusted checksum is cached, get the approved digest independently from the release owner. Stop on any mismatch or failed signature.
3. Schedule downtime. Stop the portal, workers and its PostgreSQL instance. Run the approved installer on the server, choose **Modify installation → Upgrade an existing installation** and select the existing installation. Leave the data directory in place. Setup checks a private copy and verifies a backup before switching application files.
4. Start the portal and complete the [post-update checks](#after-the-update). If startup fails, follow the [recovery steps](#if-a-move-or-upgrade-fails).

### Prepare a manual update

**Before updating**, check saved shortcuts, scripts and [Windows sign-in tasks](#windows-sign-in-task). If they point to `start-local.ps1` in the project root, change the path to `launchers\start-local.ps1` under the same project folder. Keep the working directory and any options such as `-Lan` and `-Port` unchanged.

Before changing the live installation, test the release on a separate copy and check the [database migration requirements](developer.md#upgrade-an-existing-database). Keep the old revision and private configuration in a protected rollback location. Preserve `.local`, `.venv`, `.portable`, `private-attachments`, the private `.env` file, any [separate Windows data](#separate-windows-data) and all Docker volumes.

### Native installations

If you use the [Windows sign-in task](#windows-sign-in-task), disable it before maintenance and re-enable it after the checks pass. Stop the portal, workers and manual database writes. Leave PostgreSQL running. Take a [manual backup](#take-a-manual-backup) and confirm success before updating the source. Run the commands for the host with writers still stopped.

**Windows** — use the [prepared PowerShell terminal](#windows-maintenance-terminal).

```powershell
& ./.venv/Scripts/python.exe -m pip install -r requirements.txt
& ./.venv/Scripts/python.exe manage.py migrate --noinput
& ./.venv/Scripts/python.exe manage.py check
powershell -File .\launchers\start-local.ps1 -CheckOnly
```

**macOS and Linux**

```sh
. ./.local/dev-env.sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py check
```

Start the normal launcher only after all checks pass. Native launchers check for pending migrations. Apply them manually before starting.

### Docker installations

1. Run `docker compose stop app` and stop manual writes. Stop any separate mail service from an older release using its original Compose file. Leave the database running.
2. Take a final backup using `docker compose run --rm --no-deps app python scripts/weekly_backup.py --runtime /app`. Confirm success.
3. Run `docker compose down` with the old Compose file. **Never add `--volumes` for an update.** Keep the original project and volume names, `.portable` and any external `PORTAL_PORTABLE_DIR` settings. Two source folders using the default project name on the same Docker engine share volumes.
4. Update the source and run the [Docker launcher](../README.md#install-with-docker). The application applies migrations at startup.

### After the update

Repeat the [acceptance checks](#rehearse-and-switch) in steps 3 and 4. Record the installed revision, checks and new backup time. If a check fails, follow the [recovery steps](#if-a-move-or-upgrade-fails) before reopening access.

## Email

Follow the [administrator instructions](administrator.md#2-configure-email-before-inviting-users) to set up the sending mailbox. Saved changes take effect on the next worker cycle. Saved settings override environment defaults. Look for `.local/mail-settings.json` on project-local installations, `Configuration/mail-settings.json` under separate Windows data or `/app/.local/mail-settings.json` in the Docker runtime volume. See the [environment example](../.env.example) for the available defaults.

### Mailboxes and routing

- **SMTP** sends mail. Use the provider's authorised address and security mode. The default is SSL/TLS on port 465.
- **IMAP** supports inbox review and Sent copies. The default is SSL/TLS on port 993. The first successful check skips existing messages. New mail remains on the server and unread. Staff must review incoming messages before creating a case or reply.
- **Routing.** Set `MAIL_SUPPORT_ADDRESS` for unassigned notifications and closure copies. Use `MAIL_SUPPORT_IMAP_*` for an additional support inbox. `MAIL_TRUSTED_AUTHSERV` does not enable automatic conversion. The operator handles OAuth renewal.

### Links and message privacy

- **Links.** Set `PORTAL_BASE_URL` to the reachable origin and port. Shared links require HTTPS. HTTP loopback addresses work only on the host. Test invitations, password resets, verification, case replies and inbox review using authorised accounts. Extra recipients can receive customer-facing messages without gaining portal access.
- **Privacy.** Welcome messages still deliver a temporary password to the new user. The portal skips the Sent copy and discards outstanding welcome copies during Sent synchronisation. The mail provider may independently store messages. Review provider settings and existing mailbox copies separately. The portal removes the welcome text after SMTP acceptance. Other account messages retain their original MIME until Sent synchronisation succeeds or the link expires.

### Delivery timing and retries

The worker processes up to 25 due outgoing messages per cycle and waits 30 seconds after its work. Inbox checks, backlogs and provider delays can extend the wait. **Sent** means SMTP accepted the message. Check the recipient's inbox, spam and quarantine separately.

Retryable SMTP errors wait 2, 4, 8 and 16 minutes, for five attempts in total. Permanent failures stop immediately. When delivery fails or becomes uncertain, the worker queues a single alert if a staff recipient is available. Review earlier failures in **Failed or uncertain**. Verify uncertain deliveries before choosing **Retry delivery** to avoid duplicates. A Sent-folder retry copies an eligible message without resending it. Use the exact mailbox folder name in `MAIL_SENT_FOLDER`.

When the host is stopped, queued mail waits. Verification links expire after one hour and previous-address alerts expire after seven days. Check closure reminders separately under **Settings → Cases → Case lifecycle**. Stage 2 must come before Stage 3 and after the proposal. Enter 0 to disable a reminder.

### Pause email

A host pause overrides the portal setting. Restart the native launcher or recreate the Docker app after changing the applicable setting. Resume only after reviewing queued deliveries.

| Host | Private file | Setting |
| --- | --- | --- |
| Native Windows | `.local/mail-env.ps1` or `Configuration/mail-env.ps1` with separate data | `$env:PORTAL_MAIL_PAUSED = '1'` |
| Imported Windows copy | `Configuration/dev-env.ps1` under the new data folder | Setup sets `PORTAL_MAIL_PAUSED` to `1`. Check for overrides in `mail-env.ps1` before resuming. |
| Native macOS or Linux | `.local/dev-env.sh` | `export PORTAL_MAIL_PAUSED=1` |
| Docker | `portal.env` in `.portable` or the configured `PORTAL_PORTABLE_DIR` | `PORTAL_MAIL_PAUSED=1` |

## Handover

### Prepare the handover record

Keep a private handover record. List where to retrieve secrets through the organisation's credential store. Leave the values out of the record.

- **People.** Name the service owner who approves the switch or rollback, the account administrator, the operator who restores service, the mailbox owner and the recovery key custodian. Confirm the successor can use their own account and retrieve the required keys.
- **Installation.** Record the host, operating system, release revision, application and data paths, URL, ports, firewall rules and startup tasks. For native Windows, check the [data pointer](#separate-windows-data). For Docker, record the Compose project, volumes and environment directory. Keep each installation's database, attachments, settings and keys together as a set.
- **Configuration.** Securely transfer the native environment files and saved mail settings or Docker's `portal.env`. Preserve the Django secret, database credentials, mail credentials and OAuth renewal details. Record the SMTP and IMAP endpoints, security modes, sender, support address and mailbox folders. Confirm the [approved update source and public key](#check-for-a-release) after an import.
- **Recovery.** Record the last good revision, backup time, restore test result, rollback location and unresolved issues. Keep the [encrypted archive and checksum record](#check-and-save-through-the-portal) off the host. Retain the public recipient and transfer the matching private key separately.

### Rehearse and switch

1. Have the successor restore into a [fresh Windows database and upload directory](#windows-restore) or a [separate Docker project and volumes](#docker-transfer). Keep the rehearsal isolated from users, outgoing mail and the real mailbox. For another native platform, use a [separate recovery installation](#restore-through-the-portal). Use test accounts and a test mailbox for delivery checks.
2. For a real move, record the case and user counts, block new requests and disable scheduled restarts. Stop writers and take a final backup with PostgreSQL running. Use the [native commands](#take-a-manual-backup) or steps 1 and 2 for [Docker](#docker-installations). Record the backup time. Repeat the transfer with this archive and keep the original installation intact and offline.
3. Demonstrate stop and start. Before opening access, check the target data paths, counts, a recent case and an existing attachment. Test fresh administrator, support and customer sign-ins. Verify a test case, reply and upload, confirm internal notes stay private and check that a customer cannot open another customer's conversation or download its files.
4. Obtain the owner's approval, direct users to the verified installation and enable startup only there. Check the portal URL in **Settings → Workspace → Email** and review queued mail before [lifting the pause](#pause-email). Confirm only one installation processes mail and take a new backup. Record acceptance before retiring the source and revoking the outgoing operator's access.

### If a move or upgrade fails

Stop writes and [pause mail](#pause-email). Preserve both copies, their keys, backup records and [diagnostic logs](#logs-and-diagnostics). Record the failed step and time. Share only redacted errors with the maintainer.

| Situation | Recovery action |
| --- | --- |
| Windows import failed or counts differ | Keep the imported copy offline. Compare the original with `import-check.json` in the new data folder if available. If the original is intact and no new work was accepted, restart only the original. Never point the imported application at the original data folder. |
| Upgrade failed or was interrupted | Check which revision and data path are active. Setup may restore the previous application files after a failed startup check. This does not roll back database writes. If the result is unclear, keep the portal stopped and preserve any ` - Previous`, ` - Replaced` and ` - Maintenance` folders for inspection. |
| The new portal accepted work, or the schema changed | Capture a separate backup of the newer state if possible. Restore the last good code and matching backup in isolation. Have the owner reconcile later cases, replies, attachments, account changes and sent mail before switching back. There is no automatic merge. |
