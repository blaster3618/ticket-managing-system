# Windows production

[Project home](../README.md) · [All guides](README.md) · [Production handover](production.md) · [Managed layout](deployment-layout.md)

Use this mode for one HTTPS portal per installation on Windows Server. Browsers connect to IIS on port 443. IIS serves public static files and forwards the remaining requests to Waitress on 127.0.0.1. One Windows startup task runs the portal, email and deadline processing, and encrypted weekly backups. It runs before sign-in and stays active after RDP logoff.

| Task | Start here |
| --- | --- |
| Set up a new Windows Server host | [Prerequisites](#before-you-start) → [Release](#1-prepare-a-release) → [Configuration](#2-configure-this-host) → [IIS](#3-prepare-iis) → [Database and assets](#4-prepare-the-database-and-public-assets) → [Startup](#5-install-automatic-startup) |
| Move an existing portal | [Prepare the move](#moving-an-existing-portal), then follow the existing database path on the new host |
| Keep an existing YARP proxy | [Existing YARP installations](#existing-yarp-installations). Skip the IIS and task installation steps. |
| Maintain a running server | [Daily operation](#daily-operation) · [Update and rollback](#update-and-rollback) · [Isolated recovery](#restore-an-incompatible-release) |

Each machine has a private configuration file. The examples below use `support.example.com` and `C:\TicketPortal`. Substitute your own values in the installed files and commands. Keep the downloaded source unchanged.

## Before you start

### Prepare the host and access

- Use Windows PowerShell 5.1 with the ScheduledTasks module. Install Python 3.12 for all users, PostgreSQL as an automatic Windows service with matching client tools, and [age and age-keygen](https://github.com/FiloSottile/age#installation). Python and these tools must be usable by the task account.
- Prepare DNS, a trusted certificate, IIS Static Content, URL Rewrite 2 and Application Request Routing (ARR). The server itself must be able to resolve and reach the public HTTPS name. Keep PostgreSQL and the backend port private. Use a dedicated host or isolate the backend if other local users can connect to it. A loopback address alone cannot distinguish IIS from another local process.
- On a shared server, follow the [shared Windows host checklist](production.md#shared-windows-host). Record existing sites, bindings, certificates and ARR settings. Verify independent console access, back up IIS configuration and test recovery before changing anything. Keep existing RD Web, gateway and application bindings intact.

The scripts leave IIS, certificates, firewall rules, RDP and PostgreSQL services under the host operator’s control.

### Assign permissions

Use a dedicated non-administrator Windows account with [Log on as a batch job](https://learn.microsoft.com/en-us/windows/win32/taskschd/security-contexts-for-running-tasks). Keep other users out of these directories.

| Identity | Required access |
| --- | --- |
| Task account | Read and execute the release and tools, read the configuration and modify the data folder |
| Administrators | Control writes to the release and configuration |
| IIS site identity | Read only the site root and collected static assets |

### Moving an existing portal

1. Take a verified backup and [restore it in isolation](production.md#rebuild-and-release-checks). Retain the old installation for recovery.
2. Reuse the original Django secret, restored database, matching private uploads, mail settings and backup recipient. Skip new database creation, key generation and initialisation. Keep email paused.
3. Prepare the new host below and follow the [existing database path](#existing-compatible-database). Disable the old launcher and stop all old writers at cutover. Verify the final matched backup and reconcile changes before switching traffic.

## 1. Prepare a release

Use an elevated Windows PowerShell window. Stop at any failed command. Download a reviewed release from GitHub or clone a specific trusted commit into a **new** directory. The directory containing `manage.py` is the release root.

Use the same PowerShell session through registration so the release, tool and configuration variables remain available.

```powershell
$homeDir = 'C:\TicketPortal'
$release = "$homeDir\releases\v1"
$cfg = "$homeDir\config\production.env"
$tools = "$release\deploy\windows"
New-Item -ItemType Directory -Path "$homeDir\config", "$homeDir\data\attachments", "$homeDir\site"
Set-Location -LiteralPath $release
py -3.12 -m venv .venv
$python = "$release\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
Copy-Item "$tools\production.env.example" $cfg
```

Set the private folder permissions above **before adding secrets**. Use a separate empty directory for each installation's configuration. Keep `config`, `data`, `site` and `releases` separate.

### Choose the database and backup identity

**Existing portal.** Copy the original public recipient file to the protected configuration folder. Continue to [configure this host](#2-configure-this-host) without generating a new identity.

**New portal.** [Create a dedicated PostgreSQL login and database](native-install.md#2-create-a-database-for-the-portal). Use your chosen port throughout. Run the following on a secure recovery workstation and transfer only the public recipient file to the portal configuration folder.

```powershell
age-keygen -o backup-identity.txt
age-keygen -y backup-identity.txt | Set-Content -Encoding ascii backup-recipient.txt
```

Store the private identity separately from both the host and backups. Never replace an existing recovery identity during an update.

## 2. Configure this host

Edit the **external copy** at `$cfg` with a secure text editor. Use UTF-8, one literal `KEY=value` per line. Spaces in paths and special characters in passwords are literal. Omit quotation marks and inline comments.

| Setting | What to enter |
| --- | --- |
| `DJANGO_ALLOWED_HOSTS` and `PORTAL_BASE_URL` | One lowercase DNS name and the same name with `https://`. Use port 443 and no trailing slash. |
| `DJANGO_SECRET_KEY` | A unique random value of at least 50 characters. For a new portal generate it privately using `py -3.12 -c "import secrets; print(secrets.token_urlsafe(64))"`. |
| `DJANGO_TIME_ZONE` | An IANA time zone, such as `UTC` or `Asia/Kuala_Lumpur`. |
| `PORTAL_PORT` | An unused loopback port. The example uses `8080`. |
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` | The actual PostgreSQL connection. For a local database use `127.0.0.1` and the port its service listens on, such as `5432` or `55433`. |
| `PORTAL_STATE_DIR` | A private, persistent data directory outside the release, configuration and IIS root. |
| `PRIVATE_ATTACHMENT_ROOT` | Optional existing private uploads folder. Otherwise create `attachments` under the data directory. |
| `PORTAL_PG_BIN`, `PORTAL_BACKUP_AGE`, `PORTAL_BACKUP_RECIPIENTS` | Absolute paths to the PostgreSQL bin folder, age executable and public recipient file. |
| `PORTAL_MAIL_PAUSED` | Keep `1` during setup and recovery. Change to `0` only after checking the saved portal address, sender and recipients. |

Keep `DJANGO_SETTINGS_MODULE=config.production`. This launcher requires `DJANGO_TRUST_PROXY_SSL=1`. Complete the trusted proxy setup before starting it. Never run this configuration with the LAN launcher.

## 3. Prepare IIS

Generate the site configuration from the private host and port settings. The command requires an empty directory separate from the release, private configuration, uploads and data. Never target the default site or a directory used by another application.

```powershell
& $python -B -m deploy.windows.production --config $cfg render-iis --output "$homeDir\site\web.config"
```

### Create the dedicated site

1. Create a dedicated IIS site rooted at `$homeDir\site`. Configure a hostname-specific HTTPS binding with [SNI](https://learn.microsoft.com/en-us/iis/configuration/system.applicationhost/sites/site/bindings/binding), port 443 and the correct certificate. Leave the site stopped until ready. Never map the repository, data directory, backups or uploads as the site root.
2. Review the [server-wide ARR proxy setting](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/reverse-proxy-with-url-rewrite-v2-and-application-request-routing) before enabling it. Scope changes to this site where possible. Avoid global host rewrites.
3. Allow [URL Rewrite to set the server variables](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/setting-http-request-headers-and-iis-server-variables) `HTTP_X_FORWARDED_PROTO`, `HTTP_X_FORWARDED_HOST` and `HTTP_X_FORWARDED_FOR`. The template replaces incoming headers. Leave ARR’s client port out of the forwarded IP.
4. Configure certificate renewal and verify the renewed certificate is bound to the right site. Review [IIS rebinding scope](https://learn.microsoft.com/en-us/iis/get-started/whats-new-in-iis-85/certificate-rebind-in-iis85) before enabling server-wide options. Test other sites after any shared change.

This template assumes IIS is the only proxy directly facing clients. Review [Waitress proxy trust](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html) and [Django HTTPS handling](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-proxy-ssl-header) before adding a load balancer.

## 4. Prepare the database and public assets

**Choose one path.** Check the target PostgreSQL host, port and database before running any command. Keep `staticfiles` dedicated to generated assets. Publishing replaces its managed contents.

### Empty new database

Run these commands once. The first applies migrations and collects assets. The second creates the initial administrator.

```powershell
& $python -B -m deploy.windows.production --config $cfg initialize
& $python -B -m deploy.windows.production --config $cfg admin
```

Continue to [finish the IIS mapping](#finish-the-iis-mapping).

### Existing compatible database

Place the saved `mail-settings.json` in the private data directory. Confirm that the upload directory matches this database. Run the verification first. Only publish if it succeeds.

```powershell
& $python -B -m deploy.windows.production --config $cfg verify
& $python -B -m deploy.windows.production --config $cfg publish
```

If the schema differs, stop and review the migration plan on a restored copy first.

### Finish the IIS mapping

Map the site’s `/static` virtual directory to `PORTAL_STATE_DIR\staticfiles`. Grant the IIS site identity read access there. Check request size limits against your upload policy. Start the site before registering the task.

## 5. Install automatic startup

### Check the site

Before registration, check the dedicated site from the server using your installed site name, hostname and local paths. This optional diagnostic reads the local IIS configuration and certificate store. It reports fixed labels without exporting server settings or contacting other applications.

```powershell
& "$tools\check-iis.ps1" -SiteName 'Ticket Portal' -HostName 'support.example.com' -SiteRoot "$homeDir\site" -StaticRoot "$homeDir\data\staticfiles"
```

Resolve any failure before proceeding. The diagnostic expects one HTTPS SNI binding with a local certificate, one root application, only the root and static virtual directories, ARR proxying, and the three allowed rewrite variables. It warns within 30 days of expiry. The running HTTPS check verifies the certificate name and trust chain. Follow the [shared-server checklist](production.md#shared-windows-host) before changing a live host.

### Register and start the task

Enter the dedicated Windows account credentials at the prompt. Use `-TaskName` for a distinct installation.

```powershell
& "$tools\install-service.ps1" -Config $cfg -Credential (Get-Credential)
& "$tools\start-production.ps1" -Config $cfg
& "$tools\check-production.ps1" -Config $cfg
```

The registration script creates a [boot-triggered scheduled task](https://learn.microsoft.com/en-us/windows/win32/taskschd/boottrigger) with limited privileges. It installs a small bootstrap and `deployment.json` beside the private environment file. Keep these files administrator-controlled. Update the task’s saved credentials when its password changes.

A successful check verifies the trusted HTTPS login page, public CSS, database access and a recent worker heartbeat. The first encrypted backup can briefly put the site in maintenance mode. Inspect the logs if startup takes longer than expected.

### Accept the installation

- [ ] Sign in through HTTPS, open a case and download a private attachment. Verify the saved portal URL and use a controlled email destination for testing.
- [ ] Log out of RDP and verify the portal stays available. Reboot and confirm service before anyone signs in.
- [ ] On staging, test delayed PostgreSQL startup, a worker crash and recovery, backup restoration and an update followed by rollback.
- [ ] Verify all pre-existing sites and remote access independently. Retain a working recovery route until the [handover checks](production.md#rebuild-and-release-checks) pass.

## Daily operation

For routine [database checks, downloads and restores](../README.md#database-and-backups), sign in as a superuser at the HTTPS address. Keep the original recovery key separate from the server. Use the release procedure below for upgrades and rollback.

From an elevated PowerShell window, set `$cfg` to the external environment file and `$tools` to the active release's `deploy\windows` directory. The active path is in `deployment.json`. Run the appropriate command.

### Check the running portal

```powershell
& "$tools\check-production.ps1" -Config $cfg
```

A scheduled backup returns HTTP 503 and `Retry-After: 60`. The check command distinguishes this from failure with exit code 75. Recheck after maintenance. Do not use HTTP 503 alone as a restart signal.

### Stop for maintenance

```powershell
& "$tools\stop-production.ps1" -Config $cfg
```

An explicit stop persists across reboots. The supervisor stops its own workers and allows an active backup to finish. Wait for completion before maintenance.

### Start or resume

```powershell
& "$tools\start-production.ps1" -Config $cfg
```

This clears the stop request. Run the health check again. If startup fails, inspect `PORTAL_STATE_DIR\logs` and Task Scheduler history. The supervisor retries failed children and database startup checks with delays of 5–60 seconds. Windows attempts ten supervisor restarts at one-minute intervals. After exhausting them, correct the cause and start the task again.

### Email and backup retention

- Configure delivery in **Settings → Communications → Email**. Saved settings take precedence over environment defaults. Confirm that the saved portal URL matches the public HTTPS address before lifting the host pause. Stop, edit the external file, restart and verify a test email.
- Keep the latest ten successful weekly archives in `data\backups\weekly`. Copy encrypted backups off-host. Also protect the separate configuration, database role definitions, certificates and recovery identity. Deployment backups under `data\backups\deployments` are retained separately. Review their storage and logs periodically.

See the [administrator guide](administrator.md) for portal settings and [developer tests](developer.md) for offline checks.

## Existing YARP installations

Keep the existing YARP service, certificate management, static file route and protected backend launcher in place. The portal updater leaves the installed `boot.ps1` and scheduled task in place. Skip IIS setup, `render-iis` and task registration on an existing installation.

Hosts that keep per-commit release inventories can use the [shared administration layout](deployment-layout.md). Managed hosts with the approval guard can [schedule automatic link refresh](deployment-layout.md#automatic-refresh-on-managed-windows-hosts). After each approved update or rollback, verify both release slots.

### Check the private adapter

The [Windows entry point](../deploy/windows/production.py) supports both `python -m deploy.windows.production` and Python imports of `main`, `configure`, `validate_mail` and `cli`. These functions use the [shared implementation](../deploy/production.py). Existing adapters can keep their imports. Keep the adapter, proxy configuration, runtime credentials and integrity records outside the checkout.

For custom maintenance scripts, complete these checks once before switching releases.

1. Read `Active` from the administrator-controlled `deployment.json` beside the private environment file. Validate it against the approved release directory and its verified file hashes before running its interpreter.
2. Keep the trusted bootstrap and adapter integrity checks. If scripts pin a single commit or a digest of the entire deployment record, record the approved values for each version, including rollback. A checkout cannot change those private checks.

Before switching, run the following offline checks from the prepared candidate root. They check the Python imports, supervisor arguments, loopback command and preservation of a custom bootstrap through update and rollback.

```powershell
& .\.venv\Scripts\python.exe -B -m unittest scripts.tests.test_local_runtime scripts.tests.test_windows_deployment
if ($LASTEXITCODE) { throw 'Launcher compatibility check failed.' }
& powershell.exe -NoProfile -File .\scripts\tests\test-windows-production.ps1
if ($LASTEXITCODE) { throw 'Windows release switch test failed.' }
```

### Verify YARP on staging

1. Test the actual adapter on a staging host. Confirm [YARP request transforms](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/servers/yarp/transforms-request) replace client-supplied forwarding headers. Confirm the guarded backend rejects direct requests without proxy authentication.
2. Use the site’s approved switch procedure if it has additional checks.
3. After a switch or rollback, run `check-production.ps1` from the active release, verify the login page and stylesheet through YARP and repeat the direct-access check.

## Update and rollback

### Prepare a candidate

Use an approved release in a **new folder**. A push to GitHub does not deploy automatically. Keep the old release and its virtual environment. Schedule downtime, prevent user writes, check available disk space, and verify a recent restore.

Set `$cfg` and `$tools` as in [daily operation](#daily-operation). Use the active release’s tools to perform the switch. Check the outcome of each command before continuing.

**Database changes** require explicit `-AllowMigrations` on the update command. Use this only after migration and recovery rehearsal. It disables automatic code rollback before migration begins. Matching migration names cannot guarantee semantic compatibility. Never reverse a destructive migration against the live database to recover code.

```powershell
$next = 'C:\TicketPortal\releases\v2'
Set-Location -LiteralPath $next
py -3.12 -m venv .venv
& "$next\.venv\Scripts\python.exe" -m pip install -r requirements.txt
& "$tools\update.ps1" -Config $cfg -Release $next
```

The updater checks the candidate, stops the task, takes a matched encrypted database, upload and mail-settings backup, publishes assets, switches the active path and checks startup. After a successful switch, refresh `$tools` from the new active path and repeat the [health check](#check-the-running-portal).

### Handle a failed switch

| What happened | Next step |
| --- | --- |
| Preflight failed | The running version is unchanged. Correct the candidate before retrying. |
| Backup failed | The switch is blocked. Inspect the logs and `deployment.json` before restarting. |
| Asset publication failed before the switch | Confirm the active path and schema. While stopped, republish the active release’s assets using its [publish command](#existing-compatible-database). |
| Startup failed after the switch | Inspect `deployment.json` and the logs. Check the schema and previous release before choosing rollback or isolated recovery. |

### Roll back compatible code

For a compatible release, use the previous stored path to roll back. This takes another backup and retains current case data.

```powershell
& "$tools\rollback.ps1" -Config $cfg
```

Confirm the active path, update `$tools` and repeat the HTTPS, database and worker checks. If no compatible release is available, use an isolated restore.

### Restore an incompatible release

1. Stop writers. Use the matching release on an isolated recovery host with its own PostgreSQL instance and protected working directory. Keep email paused.
2. Choose a role allowed to create a database. Supply its password through the recovery account’s PostgreSQL password file.
3. From the matching release root, substitute the actual archive filename, key and tool paths below. Use a fresh `support_restore_*` database name and an unused attachment directory.

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGUSER = 'recovery_operator'
$env:PGDATABASE = 'postgres'
& .\.venv\Scripts\python.exe scripts\recovery.py --age 'C:\Tools\age\age.exe' --pg-bin 'C:\Program Files\PostgreSQL\17\bin' restore --backup 'D:\Recovery\before-update.age' --identity 'E:\Private\backup-identity.txt' --database support_restore_01 --files 'D:\Recovery\uploads-01'
```

**Before switching traffic**, confirm the verified manifest, restore the intended database ownership and grants, and review the recovered mail file separately. Reconcile writes since the backup. Point a separately staged installation at the verified recovery copy. Keep the original deployment intact until sign-off.
