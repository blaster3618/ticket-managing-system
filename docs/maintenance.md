# Maintenance and handover

[Project home](../README.md) · [Native installation](native-install.md) · [Docker installation](../README.md#install-with-docker) · [Administrator guide](administrator.md)

For production hosts, follow the [Windows and IIS guide](windows-production.md#daily-operation) or [Linux and systemd guide](linux-production.md#operation-and-recovery). Each has a separate upgrade procedure.

Use this guide for an **existing native or Docker installation**. Run commands from its project folder. Replace example paths, stop at the first error and keep credentials out of screenshots, support cases and shared records.

| Task | Section |
| --- | --- |
| Take over the portal | [Handover](#handover) · [Routine checks](#routine-checks) |
| Start or connect | [Network access](#network-access) · [Windows maintenance terminal](#windows-maintenance-terminal) · [Account access](#account-access) |
| Manage data in the browser | [Check and back up](#check-and-save-through-the-portal) · [Restore](#restore-through-the-portal) |
| Maintain or move a host | [Command-line backup](#take-a-manual-backup) · [Updates](#updates) · [Windows restore](#windows-restore) · [Docker transfer](#docker-transfer) |
| Investigate a problem | [Email](#email) · [Delivery timing and retries](#delivery-timing-and-retries) · [Troubleshooting](#troubleshooting) |

## Handover

Record these details privately with the release. Have the incoming operator demonstrate the checks before retiring the old installation.

- **Ownership.** Record the service owner, account administrator, technical maintainer and backup key custodian, with contact details.
- **Installation.** Record the host, operating system, project folder, release revision, native or Docker setup, portal address, firewall rules, startup procedure and locations of the database and uploads. For Docker, retain the Compose project and volume names.
- **Configuration.** Transfer the appropriate `.local/dev-env.ps1` or `.local/dev-env.sh`, `.local/django-secret.txt`, `.local/mail-env.ps1`, `.local/backup-env.ps1` or `.portable/portal.env` securely. Preserve `.local/mail-settings.json` when present. Keep the Django secret, database credentials, backup recipient and matching private key.
- **Mailbox.** Record the mailbox owner, sending address, SMTP and IMAP servers, ports and security modes, inbox and Sent folder names, support address, portal URL and any OAuth renewal responsibility. Transfer credentials through a private credential store. Only one installation should process the mailbox.
- **Recovery.** Hand over the latest successful encrypted backup and matching application code. Transfer its private key separately. Record the most recent backup and restore test, unresolved issues and rollback location.

**Acceptance check.** Demonstrate startup and shutdown. Verify administrator, support and customer sign-in, expected record counts, an existing attachment, and restrictions on another customer's conversation. With test accounts, verify a case, reply, file upload, internal note privacy and email if enabled. Rehearse an isolated restore. Test accelerated closure deadlines on a separate copy.

## Routine checks

| When | Action |
| --- | --- |
| During use | Keep the host running. Check the latest worker activity and available disk space. |
| With email enabled | Check **Settings → Email** for failed or uncertain deliveries, inbox review and Sent synchronisation. |
| Weekly | Verify the date and checksum metadata of the latest successful backup. Copy it off the host and keep its key separately. |
| Before an update | Stop writers, take a final backup and preserve the matching source and private configuration. |
| Periodically | Restore into an isolated database and file directory. Review account permissions and deactivate unused accounts. |

Use [case statuses](case-lifecycle.md) and the [reporting dictionary](data-dictionary.md) to interpret exports. A CSV or transcript covers only selected records. Use a full backup for recovery.

## Network access

See [start and stop commands](../README.md#start-or-stop-an-existing-installation). Closing the browser leaves the host running. Native launchers stop with Ctrl+C and leave PostgreSQL running. Docker containers continue after the launcher terminal closes.

| Host | Trusted LAN access | Other port |
| --- | --- | --- |
| Native Windows | `launchers\start-local.bat` enables the LAN. Run `.\launchers\start-local.ps1` for host-only access. | `powershell -File .\launchers\start-local.ps1 -Lan -Port 18080` |
| Native macOS or Linux | Replace the example with the host address in `PORTAL_LAN_HOST=192.168.1.20 sh ./launchers/start-local.sh`. | The launcher uses port 8080. |
| Docker on Windows | Run `.\launchers\start-portable.bat -Lan` with the Linux engine running. | Set `$env:PORTAL_PORT = '18080'` in PowerShell before running the launcher. |
| Docker on macOS or Linux | Run `sh ./launchers/start-portable.sh --lan`. | Use `PORTAL_PORT=18080 sh ./launchers/start-portable.sh --lan`. |

Docker now publishes the web port to this computer only by default. To switch modes, run `docker compose down` in the same project folder, keep the volumes and restart with or without the LAN option. Existing Docker LAN users must include the option after updating. Reopening an already running portal leaves its network settings unchanged.

LAN mode listens on all IPv4 interfaces. Restrict the web port to the trusted network with the host firewall. Use the printed address on other devices. Repeat any port override after a restart. Keep PostgreSQL private. For internet access, set up [production HTTPS](production.md) separately and review the address used by email links. The Windows installer preview stays local.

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

On a migrated host, `.local/state-dir.txt` contains the full path to the protected data folder, typically `C:\ProgramData\Ticket Support System`. Keep this pointer, the runtime binaries and the virtual environment when updating the application. Keep write access to the data folder limited to trusted operators and the account running the portal. The configuration contains secrets and PowerShell scripts.

| Data folder | Contents |
| --- | --- |
| `Database` and `Attachments` | Bundled PostgreSQL data and private uploads. Stop PostgreSQL before copying its data directory. |
| `Configuration` | Native environment files, saved mail settings and startup preference |
| `Recovery` | Native recovery key, public recipient and any retained original files |
| `Backups` and `Logs` | Encrypted backups, launcher, worker and PostgreSQL logs |
| `Docker`, if configured | Separate Docker environment and keys. Database, attachments and runtime remain in Docker volumes. |

For this layout, use these paths wherever this guide refers to the older project-local folders. The ignored project `.env` points Compose to the Docker folder through `PORTAL_PORTABLE_DIR`. Preserve it when replacing the code. Keep both keys separate and back them up securely off the host.

If a pointer or data folder goes missing, stop and recover the original path and contents before launching. Never initialise a new database or generate replacement keys as a repair. A retained pre-move copy only includes work up to the move. Preserve newer work before any rollback.

## Windows maintenance terminal

In PowerShell, load the native configuration in the project folder. These settings apply to this terminal.

```powershell
. ./launchers/native-state.ps1
$state = Get-NativeStateDirectory -ProjectRoot (Get-Location).Path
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
```

If `PORTAL_PG_BIN` is configured, start the separate PostgreSQL service. The original bundled runtime can start its own database. Run `powershell -File .\launchers\start-local.ps1 -CheckOnly` to check dependencies without starting the portal workers. Confirm the database and upload directory without printing passwords.

```powershell
& ./.venv/Scripts/python.exe manage.py shell -c "from django.conf import settings; d=settings.DATABASES['default']; print(d['HOST'], d['PORT'], d['NAME']); print(settings.PRIVATE_ATTACHMENT_ROOT)"
```

On macOS and Linux, use `. ./.local/dev-env.sh` in the project directory and call `.venv/bin/python`.

## Account access

Follow the [administrator guide](administrator.md) to set up groups, companies, accounts and roles. A verified case contact has no automatic right to sign in. Changing an assigned group affects new submissions and available summaries. Existing cases retain their recorded group, company and requester.

Use **Forgot password** when mail is available. The portal has no universal administrator password. If no administrator can sign in, an authorised operator can reset a known account with one of these commands.

| Installation | Reset command |
| --- | --- |
| Windows, after loading the maintenance environment | `& ./.venv/Scripts/python.exe manage.py changepassword YOUR_ADMIN_USERNAME` |
| macOS or Linux, after loading the native environment | `.venv/bin/python manage.py changepassword YOUR_ADMIN_USERNAME` |
| Docker | `docker compose exec app python manage.py changepassword YOUR_ADMIN_USERNAME` |

The command prompts privately. It leaves the role and active state unchanged. Use `createsuperuser` for the first administrator of an empty installation.

Signed-in users must enter their current password to change their password or primary email. At first sign-in, enter the temporary password again. New passwords need at least eight characters and matching confirmation. Other profile edits, including username changes, do not require a password. Users who have forgotten their password can use the sign-in page's reset link.

- **Profile email changes** require confirmation from the new mailbox while signed in to the same account. Alerts go to the old address on request and completion. Those alerts contain no verification token.
- **Administrators** use their own profile for personal email changes. When an administrator changes another user's email, it takes effect directly. The new address needs verification. The old address receives an alert when email is enabled.
- **Case notifications** follow a confirmed change for matching primary To addresses and pending or failed notifications. Other case contacts and Cc addresses stay unchanged. Queued welcome messages and assigned-owner notifications also follow the change. Check uncertain deliveries before retrying. Sent and in-flight messages cannot be recalled.

## Backups

### Check and save through the portal

Sign in as a superuser and open **Settings → Administration → Database and backups**. **Check again** reads the connected PostgreSQL database name, database size and total case and user counts. The page lists completed backups whose checksums match their completion records. A checksum confirms the archive is unchanged. Test recovery on a separate installation to confirm that your key works.

1. Choose **Back up now** to save an encrypted copy on the host. Wait for the success message. While a backup or restore runs, the portal can briefly be unavailable.
2. Choose **Download** beside the desired date. Save this `.age` file off the host. Keep the original recovery key below in a separate secure location. The browser restore needs the archive and the matching key. The host also keeps a `.json` checksum record for managed copies.
3. Check the list weekly. If an expected backup is missing, check disk space and the [backup log](#logs-and-diagnostics). Preserve private configuration separately when moving computers.

The running service backs up every seven days and starts immediately if overdue. It retains the latest ten successful managed backups per database. It removes older archive and metadata pairs only after success. Failures retry hourly and preserve earlier copies. Changes after the latest successful backup could be lost if the host fails.

| Installation | Private key | Backup location |
| --- | --- | --- |
| Native with [separate Windows data](#separate-windows-data) | `Recovery/backup-identity.txt` under the data folder | `Backups/weekly` under the same folder |
| Native with project-local settings | `.local/stage6/backup-identity.txt` by default | Database-specific folder under `.local/backups/weekly` |
| Docker | `Docker/backup-identity.txt` under the separate data folder or `.portable/backup-identity.txt` on the host | Database-specific folder under `/app/.local/backups/weekly` in the runtime volume |

Retain the matching `backup-recipient.txt` and any overrides. The private key must match the recipient used when the archive was created. A replacement key cannot decrypt older archives. Preserve the environment files and keys separately. The encrypted archive contains the database, uploads, saved portal mail settings when present and a verification manifest.

### Restore through the portal

**This changes the active portal.** Use a trusted backup from the same application version and a dedicated portal database. Schedule downtime and stop manual database changes. Make sure you know a working administrator login from the backup. Accounts, passwords, permissions and cases will return to their saved state.

1. Open the portal on the host at [127.0.0.1](http://127.0.0.1:8080/) or use HTTPS. Sign in as a superuser and go to **Settings → Administration → Database and backups**.
2. Choose **Restore** beside a saved backup, or **Restore from file** to select a previously downloaded `.age` archive. For a new computer, first set up a separate installation and its first administrator. Keep the original portal offline during a move.
3. Select the matching original `backup-identity.txt`, enter your current administrator password and type `RESTORE`. Choose **Restore database** once and wait. The portal takes a safety backup before replacing records, checks the restored tables and attachments, and signs everyone out on success.
4. Sign in with a restored account. Check the counts, roles, recent cases and an attachment. The portal keeps the current host’s mail credentials and switches automatic email off. Review **Settings → Email**, especially queued messages, before enabling it again. Save a new backup after verification.

If necessary, restore the safety backup using the key for the destination host. A safety backup counts towards the ten-copy limit. Newer uploads remain in private storage and can appear in later full backups even if their records were rolled back. Keep all copies private.

If the portal cannot start, no administrator can sign in, the current files cannot pass a safety backup, or the archive exceeds the server’s upload limit, use an isolated recovery installation. See [Windows restore](#windows-restore) or [Docker transfer](#docker-transfer). Use separate volumes for a rehearsal. Two clones on the same Docker engine can share storage.

### Take a manual backup

Stop manual SQL changes, migrations and reset scripts. The backup coordinates with the portal and can briefly return a maintenance response. Confirm that it prints the encrypted `.age` archive path. Keep the matching `.json` checksum and completion record. Filenames use UTC.

**Windows** — prepare the [maintenance terminal](#windows-maintenance-terminal) first.

```powershell
& ./.venv/Scripts/python.exe scripts/weekly_backup.py --runtime . --check-config
& ./.venv/Scripts/python.exe scripts/weekly_backup.py --runtime .
```

**macOS and Linux**

```sh
. ./.local/dev-env.sh
.venv/bin/python scripts/weekly_backup.py --runtime . --check-config
.venv/bin/python scripts/weekly_backup.py --runtime .
```

**Docker** — run the backup inside the running container, then copy the archive and matching metadata out. Substitute the actual directory and filenames. Use unused destination names.

```sh
docker compose exec app python scripts/weekly_backup.py --runtime /app
docker compose cp app:/app/.local/backups/weekly/DIRECTORY/ARCHIVE.age ./transfer.age
docker compose cp app:/app/.local/backups/weekly/DIRECTORY/ARCHIVE.json ./transfer.json
```

## Updates

### Check for a release

An active superuser can open **Settings → Software updates** to see the running version, latest stable release, notes and last successful check. The Settings badge appears when a newer release is available. **Check for updates** refreshes the result manually. A failed check keeps the last successful result visible and pauses downloads. The portal never starts an installer.

The server operator sets the following values in the private deployment environment. For a Windows installation use literal `$env:NAME = 'value'` lines in the existing `Configuration\dev-env.ps1`. In Docker use the private `portal.env`, and in production use the private service environment file. Restart the portal and worker after a change.

| Setting | Purpose |
| --- | --- |
| `PORTAL_UPDATE_REPOSITORY` | Public GitHub `owner/repository` approved by the operator. Leave empty to disable all checks. |
| `PORTAL_UPDATE_AUTOMATIC` | Defaults to `1` for daily checks by the existing background worker. Use `0` for manual checks only. |
| `PORTAL_UPDATE_PUBLIC_KEY` | Base64 of the approved 32-byte Ed25519 public key. Obtain it independently from the release owner. An empty value allows notifications only. Never put a private key or GitHub token here. |

Only the configured public repository and its release assets are requested. The checker sends no case data, portal credentials or local version. Private repositories require a separate public distribution repository or offline delivery. A change of operator or repository requires explicit approval of the source and key. A new native import preserves an automatic-check opt-out and requires fresh source and key configuration.

### Installer-managed Windows portal

1. Review the notes and verify a current encrypted backup and a separate copy of the recovery key. Use HTTPS or open the portal on the server at `127.0.0.1`.
2. Choose **Download installer**. The portal checks the signed release manifest again and verifies the file size and SHA-256 before returning the file. For an offline transfer, download the named file on a connected computer. On the server run `Get-FileHash -Algorithm SHA256 -LiteralPath 'path-to-installer.exe'` and compare it with the verified checksum under **Offline download and verification**. If no trusted checksum is cached, get the approved digest independently from the release owner. Stop on any mismatch or failed signature.
3. Schedule downtime. Stop the portal, workers and its PostgreSQL instance. Run the approved installer on the server, choose **Upgrade** and select the existing installation. Leave the data directory in place. Setup checks a private copy and verifies a backup before switching application files.
4. Start the portal and complete the checks below. If the startup check fails, Setup attempts to restore the previous application. Keep the old revision and matching backup available for recovery.

Manual source installations and Docker deployments should follow their existing procedures below. Unsigned CI previews are ineligible for portal downloads.

### Prepare a manual update

**Before updating**, check saved shortcuts, scripts and [Windows sign-in tasks](#windows-sign-in-task). If they point to `start-local.ps1` in the project root, change the path to `launchers\start-local.ps1` under the same project folder. Keep the working directory and any options such as `-Lan` and `-Port` unchanged.

Before changing the live installation, test the release on a separate copy and check the [database migration requirements](developer.md#upgrade-an-existing-database). Keep the old revision and private configuration in a protected rollback location. Preserve `.local`, `.venv`, `.portable`, `private-attachments` and any Docker volumes.

### Native installations

If you use the [Windows sign-in task](#windows-sign-in-task), disable it before maintenance and re-enable it after the checks pass. Stop the portal, workers and manual database writes. Leave PostgreSQL running. Take a [manual backup](#take-a-manual-backup) and confirm success before updating the source. Run the commands for the host with writers still stopped.

**Windows** — use the prepared PowerShell terminal.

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
3. Run `docker compose down` with the old Compose file. **Never add `--volumes` for an update.** Keep the original project and volume names and `.portable`. Two source folders using the default project name on the same Docker engine share volumes.
4. Update the source and run the [Docker launcher](../README.md#install-with-docker). The application applies migrations at startup.

### After the update

Check sign-in for all roles, an existing case, an authorised attachment download, customer access restrictions and mail health. Take a new backup. Record the release and checks performed. If rollback is required after an incompatible migration, restore the matching backup and code together. Reconcile any work recorded since the backup before switching back.

## Windows restore

Use a **new database and new upload directory**. Never copy a running PostgreSQL data directory between computers. For a rehearsal, keep the restored workers stopped. For a real switch, stop the source writers, leave PostgreSQL running and take a final backup.

Prepare the [destination maintenance terminal](#windows-maintenance-terminal). The example uses bundled Windows tools. With a separate PostgreSQL service, substitute the configured `PORTAL_BACKUP_AGE` and `PORTAL_PG_BIN` paths. Use a database account authorised to create the new database.

Use the correct backup and identity paths. The target directory must not exist and the database name must start with `support_restore_` or `support_pilot_`.

```powershell
$restored = if ($state) { Join-Path $state 'Recovery/restored-files-01' } else { '.local/restored-files-01' }
& ./.venv/Scripts/python.exe scripts/recovery.py --age '.local/tools/age/age/age.exe' --pg-bin '.local/pgsql/bin' restore --backup 'D:\SecureTransfer\backup.age' --identity 'D:\SecureKeys\backup-identity.txt' --database support_restore_recovery_01 --files $restored
```

Require **Verified isolated restore**. Preserve failed attempts for investigation and use new target names when retrying. Recovered mail settings, when present, are written beside the restored directory as `DATABASE-mail-settings.json` and remain inactive.

**Stop here for a rehearsal.** For an actual switch, keep all writers stopped.

1. Preserve the original database, private configuration and uploads together in a protected rollback location.
2. Put the complete verified file set in the directory specified by `$env:PRIVATE_ATTACHMENT_ROOT`. Keep it separate from the old uploads.
3. In the maintenance terminal's `$config` folder, point `PGDATABASE` in `dev-env.ps1` at the new database. Retain the appropriate destination credentials. Changing the Django secret can invalidate sessions and links.
4. Set `$env:PORTAL_MAIL_PAUSED = '1'` in `mail-env.ps1` in that folder. If restoring the mail configuration, preserve the current file privately and copy the recovered settings to `mail-settings.json` in the same folder.
5. Reload the maintenance environment. Run `.\launchers\start-local.ps1 -CheckOnly`, start the portal, verify the accounts, roles, cases and attachment permissions, then take a fresh backup.
6. Keep the old system offline. Review pending messages for deliveries that may already have occurred. Remove the pause from the environment file and terminal, then restart when safe. Keep the previous data until acceptance and reconcile later work before any rollback.

## Docker transfer

1. Use the matching release on the destination. Complete [Docker startup](../README.md#install-with-docker) with separate storage. For a final move, stop all source writers, take a final encrypted backup and keep the source intact and offline.
2. Run `docker compose stop app` at the destination. Leave its database running. Stop manual SQL changes and migrations.
3. In a private `.portable/transfer` folder, place the archive as `backup.age` and the matching private key as `identity.txt`. Use unused target names.

```sh
docker compose run --rm --no-deps -v ./.portable/transfer:/transfer:ro app python scripts/recovery.py --age /usr/bin/age --pg-bin /usr/lib/postgresql/17/bin restore --backup /transfer/backup.age --identity /transfer/identity.txt --database support_restore_move --files /app/.local/restored-move-files
```

Wait for **Verified isolated restore**. **Stop here for a rehearsal.** For a real switch, preserve the destination's original `.portable/portal.env` and update these values inside it. Leave `POSTGRES_DB` unchanged.

```ini
PGDATABASE=support_restore_move
PRIVATE_ATTACHMENT_ROOT=/app/.local/restored-move-files
PORTAL_MAIL_PAUSED=1
```

If recovery produced mail settings, preserve the current `/app/.local/mail-settings.json` privately and copy `/app/.local/support_restore_move-mail-settings.json` to that path inside the runtime volume. Run `docker compose up -d app`. Verify users, cases, files and permissions. Review restored outgoing mail before removing the pause and running `docker compose up -d app` again.

Take a fresh backup. Secure both private keys for their respective archives and remove the temporary transfer identity. The restored uploads are in the persistent runtime volume. To roll back, stop the destination first, restore its prior configuration or return to the intact source, and reconcile new work before switching.

## Email

Follow the [administrator instructions](administrator.md#2-configure-email-before-inviting-users) to set up the sending mailbox. Saved changes take effect on the next worker cycle. The private `.local/mail-settings.json` overrides environment defaults. Docker keeps it in the runtime volume. See the [environment example](../.env.example) for the available defaults.

- **SMTP** sends mail. Use the provider's authorised address and security mode. The default is SSL/TLS on port 465.
- **IMAP** supports inbox review and Sent copies. The default is SSL/TLS on port 993. The first successful check skips existing messages. New mail remains on the server and unread. Staff must review incoming messages before creating a case or reply.
- **Routing.** Set `MAIL_SUPPORT_ADDRESS` for unassigned notifications and closure copies. Use `MAIL_SUPPORT_IMAP_*` for an additional support inbox. `MAIL_TRUSTED_AUTHSERV` does not enable automatic conversion. The operator handles OAuth renewal.
- **Links.** Set `PORTAL_BASE_URL` to the reachable origin and port. Shared links require HTTPS. HTTP loopback addresses work only on the host. Test invitations, password resets, verification, case replies and inbox review using authorised accounts. Extra recipients can receive customer-facing messages without gaining portal access.
- **Privacy.** Welcome messages still deliver a temporary password to the new user. The portal skips the Sent copy and discards outstanding welcome copies during Sent synchronisation. The mail provider may independently store messages. Review provider settings and existing mailbox copies separately. The portal removes the welcome text after SMTP acceptance. Other account messages retain their original MIME until Sent synchronisation succeeds or the link expires.

### Delivery timing and retries

The worker processes up to 25 due outgoing messages per cycle and waits 30 seconds after its work. Inbox checks, backlogs and provider delays can extend the wait. **Sent** means SMTP accepted the message. Check the recipient's inbox, spam and quarantine separately.

Retryable SMTP errors wait 2, 4, 8 and 16 minutes, for five attempts in total. Permanent failures stop immediately. When delivery fails or becomes uncertain, the worker queues a single alert if a staff recipient is available. Review earlier failures in **Failed or uncertain**. Verify uncertain deliveries before choosing **Retry delivery** to avoid duplicates. A Sent-folder retry copies an eligible message without resending it. Use the exact mailbox folder name in `MAIL_SENT_FOLDER`.

When the host is stopped, queued mail waits. Verification links expire after one hour and previous-address alerts expire after seven days. Check closure reminders separately under **Settings → Case lifecycle**. Stage 2 must come before Stage 3 and after the proposal. Enter 0 to disable a reminder.

### Pause email

A host pause overrides the portal setting. Restart the native launcher or recreate the Docker app after changing the applicable setting. Resume only after reviewing queued deliveries.

| Host | Private file | Setting |
| --- | --- | --- |
| Native Windows | `.local/mail-env.ps1` | `$env:PORTAL_MAIL_PAUSED = '1'` |
| Native macOS or Linux | `.local/dev-env.sh` | `export PORTAL_MAIL_PAUSED=1` |
| Docker | `.portable/portal.env` | `PORTAL_MAIL_PAUSED=1` |

## Troubleshooting

Record the failure time, host, address and action. Check for an existing launcher before starting another. Keep the relevant logs private and redact sensitive details before sharing an error.

| Symptom | First check |
| --- | --- |
| Native setup is missing | Follow the [native installation guide](native-install.md) in the project folder. |
| PostgreSQL is unavailable | Check the service, host, port and [database login](native-install.md#2-create-a-database-for-the-portal). |
| Docker cannot connect | Start the Linux engine and wait for `docker info` to report a server. |
| Port is busy or another device cannot connect | Check [network access](#network-access), the current LAN address, firewall and Wi-Fi client isolation. |
| Backup identity is missing | Restore the matching key and recipient files. A directory named `backup-recipient.txt` is invalid. |
| Pending migrations | Stop and follow the [update procedure](#updates). |
| Mail or automatic closure is delayed | Check **Settings → Email** for worker health. For closure, check **Solution proposed** and its deadline. |
| Backup is missing | Verify free space, the last successful archive date and `backup.log`. |

### Logs and diagnostics

Each supervisor launch creates a dated directory under the log folder. Production uses `PORTAL_STATE_DIR/logs`. The supervisor limits each of `mail.log`, `web.log`, `backup.log`, `preflight.log` and `supervisor.log` to 1 MiB plus three previous files. Read `.3`, `.2`, `.1` and then the current file in chronological order. A line can span two files. These limits apply per launch and exclude operating system, database and launcher logs.

If a log cannot be written or rotated, the supervisor keeps reading worker output and retries on the next block. Output lost during the outage cannot be recovered. Check `supervisor.log` for the affected filename, error number and recovery message. If that file is also unavailable, check the supervisor console or service journal. Check free space, permissions and file locks, then confirm that logging resumes and the mail heartbeat advances. A disk failure can still prevent database or attachment writes.

- With [separate Windows data](#separate-windows-data), look in `Logs` for `launcher-*.log`, `postgres.log` and dated runtime folders. Other native installations use `.local/logs` and the PostgreSQL service log or `.local/postgres.log`. Read the latest runtime's `supervisor.log`, `web.log`, `mail.log` and `backup.log`.
- For Docker, run `docker compose ps` and `docker compose logs --tail 100 app db`. List runtime logs with `docker compose exec app ls -lt /app/.local/logs`. Copy a selected folder to an unused destination with `docker compose cp app:/app/.local/logs/LOG_FOLDER ./diagnostic-logs`.
- For authorised database inspection, load the maintenance environment and make `psql` available on PATH. On Windows run `& ./.venv/Scripts/python.exe manage.py dbshell`. Begin with `BEGIN READ ONLY;` and finish with `ROLLBACK;` and `\q`. Direct database access bypasses portal permissions.
- After a verified backup, an operator may use `manage.py cleanup_attachments` or `manage.py clearsessions` through the configured Python environment. These can delete records. Never manually remove approved uploads.
- Keep [tests and migrations](developer.md) with the source. Preserve recovery material under `.local/migrations`, operational logs needed for investigation and all active configuration. Older launch directories remain until an operator archives or removes them. Keep completed diagnostic exports private.
