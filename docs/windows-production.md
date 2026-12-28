# Windows production

[Choose an installation](../README.md) · [Administrator guide](administrator.md) · [Developer tests](developer.md)

**Already using YARP?** Go to [Existing YARP installations](#existing-yarp-installations). The installation steps below set up IIS.

Use this mode for one HTTPS portal per installation on Windows Server. Browsers connect to IIS on port 443. IIS serves public static files and forwards the remaining requests to Waitress on 127.0.0.1. One Windows startup task runs the portal, email and deadline processing, and encrypted weekly backups. It runs before sign-in and stays active after RDP logoff.

Each machine has a private configuration file. The examples below use `support.example.com` and `C:\TicketPortal`. Substitute your own values in the installed files and commands. Keep the downloaded source unchanged.

## Before you start

- Use Windows PowerShell 5.1 with the ScheduledTasks module. Install Python 3.12 for all users, PostgreSQL as an automatic Windows service with matching client tools, and [age and age-keygen](https://github.com/FiloSottile/age#installation). Python and these tools must be usable by the task account.
- Prepare DNS, a trusted certificate, IIS Static Content, URL Rewrite 2 and Application Request Routing (ARR). The server itself must be able to resolve and reach the public HTTPS name. Keep PostgreSQL and the backend port private. Use a dedicated host or isolate the backend if other local users can connect to it. A loopback address alone cannot distinguish IIS from another local process.
- On a shared server, record existing sites, bindings, certificates and ARR settings. Verify independent console access, back up IIS configuration and test recovery before changing anything. Keep existing RD Web, gateway and application bindings intact. The scripts do not configure IIS, certificates, firewall rules, RDP or PostgreSQL services.
- Use a dedicated non-administrator Windows account with [Log on as a batch job](https://learn.microsoft.com/en-us/windows/win32/taskschd/security-contexts-for-running-tasks). Grant it read and execute access to the release and tools, read access to configuration, and Modify access to the data folder. Restrict write access to the release and configuration to administrators. Keep other users out of these directories. IIS needs read access only to its site root and collected static assets.

**Moving an existing portal?** Take a verified backup, restore it in isolation and retain the old installation for recovery. Reuse the original Django secret, database, private uploads, mail settings and backup recipient. Disable the old launcher and stop all old writers at cutover. Keep email paused until you verify the new installation. Skip the new database, key generation and initialization steps.

## 1. Prepare a release

Use an elevated Windows PowerShell window. Stop at any failed command. Download a reviewed release from GitHub or clone a specific trusted commit into a **new** directory. The directory containing `manage.py` is the release root.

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

For a new portal, [create a dedicated PostgreSQL login and database](native-install.md#2-create-a-database-for-the-portal). Use your chosen port throughout. Create the age identity on a secure recovery workstation and transfer only the public recipient file to the portal configuration folder.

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

1. Create a dedicated IIS site rooted at `$homeDir\site`. Configure a hostname-specific HTTPS binding with [SNI](https://learn.microsoft.com/en-us/iis/configuration/system.applicationhost/sites/site/bindings/binding), port 443 and the correct certificate. Leave the site stopped until ready. Never map the repository, data directory, backups or uploads as the site root.
2. Review the [server-wide ARR proxy setting](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/reverse-proxy-with-url-rewrite-v2-and-application-request-routing) before enabling it. Allow [URL Rewrite to set the server variables](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/setting-http-request-headers-and-iis-server-variables) `HTTP_X_FORWARDED_PROTO`, `HTTP_X_FORWARDED_HOST` and `HTTP_X_FORWARDED_FOR`. Scope changes to this site where possible. The template replaces incoming headers. Leave ARR's client port out of the forwarded IP. Avoid global host rewrites.
3. After collecting assets in step 4, map the site's `/static` virtual directory to `PORTAL_STATE_DIR\staticfiles`. Grant the IIS site identity read access there. Check request size limits against your upload policy. Start the site.
4. Configure certificate renewal and verify the renewed certificate is bound to the right site. Review [IIS rebinding scope](https://learn.microsoft.com/en-us/iis/get-started/whats-new-in-iis-85/certificate-rebind-in-iis85) before enabling server-wide options. Test other sites after any shared change.

This template assumes IIS is the only proxy directly facing clients. Review [Waitress proxy trust](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html) and [Django HTTPS handling](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-proxy-ssl-header) before adding a load balancer.

## 4. Prepare the database and public assets

For an **empty, new database** run these commands once. The first applies migrations and collects assets. The second creates the initial administrator.

```powershell
& $python -B -m deploy.windows.production --config $cfg initialize
& $python -B -m deploy.windows.production --config $cfg admin
```

For an **existing, compatible database** use these commands instead. Place the saved `mail-settings.json` in the private data directory. Confirm that the upload directory matches this database. Keep `staticfiles` dedicated to generated assets. Publishing replaces its managed contents.

```powershell
& $python -B -m deploy.windows.production --config $cfg verify
& $python -B -m deploy.windows.production --config $cfg publish
```

If the schema differs, review the migration plan on a restored copy first. Complete the static directory mapping in step 3 before starting the task.

## 5. Install automatic startup

Before registration, check the dedicated site from the server using your installed site name, hostname and local paths. This optional diagnostic reads the local IIS configuration and certificate store. It reports fixed labels without exporting server settings or contacting other applications.

```powershell
& "$tools\check-iis.ps1" -SiteName 'Ticket Portal' -HostName 'support.example.com' -SiteRoot "$homeDir\site" -StaticRoot "$homeDir\data\staticfiles"
```

Resolve any failure before proceeding. The diagnostic expects one HTTPS SNI binding with a local certificate, one root application, only the root and static virtual directories, ARR proxying, and the three allowed rewrite variables. It warns within 30 days of expiry. The running HTTPS check verifies the certificate name and trust chain. Follow the [shared-server checklist](production.md#shared-windows-host) before changing a live host.

```powershell
& "$tools\install-service.ps1" -Config $cfg -Credential (Get-Credential)
& "$tools\start-production.ps1" -Config $cfg
& "$tools\check-production.ps1" -Config $cfg
```

Enter the dedicated Windows account credentials at the prompt. The installer registers a [boot-triggered scheduled task](https://learn.microsoft.com/en-us/windows/win32/taskschd/boottrigger) with limited privileges. It installs a small bootstrap and `deployment.json` beside the private environment file. Keep these files administrator-controlled. Update the task's saved credentials when its password changes. Use `-TaskName` for a distinct installation.

A successful check verifies the trusted HTTPS login page, public CSS, database access and a recent worker heartbeat. The first encrypted backup can briefly put the site in maintenance mode. Inspect the logs if startup takes longer than expected.

**Acceptance checks** — Test sign-in, a case and private download, a controlled email, logout from RDP, and a reboot with nobody signing in. On a staging host, test delayed PostgreSQL startup, a worker crash, recovery, backup restoration and an update followed by rollback. Verify all pre-existing sites and remote access independently. Keep a working recovery route until these checks pass.

## Daily operation

For routine [database checks, downloads and restores](../README.md#database-and-backups), sign in as a superuser at the HTTPS address. Keep the original recovery key separate from the server. Use the release procedure below for upgrades and rollback.

From an elevated PowerShell window, set `$cfg` to the external environment file and `$tools` to the active release's `deploy\windows` directory. The active path is in `deployment.json`. Run the appropriate command.

```powershell
& "$tools\check-production.ps1" -Config $cfg
& "$tools\stop-production.ps1" -Config $cfg
& "$tools\start-production.ps1" -Config $cfg
```

- An explicit stop persists across reboots. The supervisor stops its own workers and allows an active backup to finish. Wait for completion before maintenance. Use the start command to clear the stop request.
- Check `PORTAL_STATE_DIR\logs` and Task Scheduler history. The supervisor retries failed children and database startup checks with delays of 5–60 seconds. Windows attempts ten supervisor restarts at one-minute intervals. After exhausting them, correct the cause and start the task again.
- A scheduled backup returns HTTP 503 and `Retry-After: 60`. The check command distinguishes this from failure with exit code 75. Recheck after maintenance. Do not use HTTP 503 alone as a restart signal.
- Configure delivery in **Settings → Email**. Saved settings take precedence over environment defaults. Confirm that the saved portal URL matches the public HTTPS address before lifting the host pause. Stop, edit the external file, restart and verify a test email.
- Keep the latest ten successful weekly archives in `data\backups\weekly`. Copy encrypted backups off-host. Also protect the separate configuration, database role definitions, certificates and recovery identity. Deployment backups under `data\backups\deployments` are retained separately. Review their storage and logs periodically.

## Existing YARP installations

Hosts that keep per-commit release inventories can use the [shared administration layout](deployment-layout.md). Managed hosts with the approval guard can [schedule automatic link refresh](deployment-layout.md#automatic-refresh-on-managed-windows-hosts). After each approved update or rollback, verify both release slots.

Keep the existing YARP service, certificate management, static file route and protected backend launcher in place. The portal updater leaves the installed `boot.ps1` and scheduled task in place. Skip IIS setup, `render-iis` and task registration on an existing installation.

The [Windows entry point](../deploy/windows/production.py) supports both `python -m deploy.windows.production` and Python imports of `main`, `configure`, `validate_mail` and `cli`. These functions use the [shared implementation](../deploy/production.py). Existing adapters can keep their imports. Keep the adapter, proxy configuration, runtime credentials and integrity records outside the checkout.

**One-time setup for custom maintenance scripts.** Read `Active` from the administrator-controlled `deployment.json` beside the private environment file. Validate it against the approved release directory and its verified file hashes before running its interpreter. Keep the trusted bootstrap and adapter integrity checks. If scripts pin a single commit or a digest of the entire deployment record, have the release process record the approved values for each version, including rollback. A checkout cannot change those private checks.

Before switching, run the following offline checks from the prepared candidate root. They check the Python imports, supervisor arguments, loopback command and preservation of a custom bootstrap through update and rollback.

```powershell
& .\.venv\Scripts\python.exe -B -m unittest scripts.tests.test_local_runtime scripts.tests.test_windows_deployment
if ($LASTEXITCODE) { throw 'Launcher compatibility check failed.' }
& powershell.exe -NoProfile -File .\scripts\tests\test-windows-production.ps1
if ($LASTEXITCODE) { throw 'Windows release switch test failed.' }
```

Test the actual adapter on a staging host. Confirm [YARP request transforms](https://learn.microsoft.com/en-us/aspnet/core/fundamentals/servers/yarp/transforms-request) replace client-supplied forwarding headers and the guarded backend rejects direct requests without proxy authentication. Use the site's approved switch procedure if it has additional checks. After a switch or rollback, run `check-production.ps1` from the active release, verify the login page and stylesheet through YARP, and repeat the direct-access check.

## Update and rollback

Use an approved release in a **new folder**. A push to GitHub does not deploy automatically. Keep the old release and its virtual environment. Schedule downtime, prevent user writes, check available disk space, and verify a recent restore.

```powershell
$next = 'C:\TicketPortal\releases\v2'
Set-Location -LiteralPath $next
py -3.12 -m venv .venv
& "$next\.venv\Scripts\python.exe" -m pip install -r requirements.txt
& "$tools\update.ps1" -Config $cfg -Release $next
```

The updater checks the candidate, stops the task, takes a matched encrypted database, upload and mail-settings backup, publishes assets, switches the active path and checks startup. A preflight failure leaves the running version alone. After a failure during the switch, inspect `deployment.json` and the logs before restarting. A failed backup blocks the switch. If publication failed before the switch, republish the active release's assets while stopped.

For a compatible release, use the previous stored path to roll back. This takes another backup and retains current case data.

```powershell
& "$tools\rollback.ps1" -Config $cfg
```

**Database changes** require explicit `-AllowMigrations` on the update command. Use this only after migration and recovery rehearsal. It disables automatic code rollback before migration begins. Matching migration names cannot guarantee semantic compatibility. Never reverse a destructive migration against the live database to recover code.

### Restore an incompatible release

Stop writers. Use the matching release on an isolated recovery host with its own PostgreSQL instance and protected working directory. Choose a role allowed to create a database. Supply its password through the recovery account's PostgreSQL password file. Use a fresh `support_restore_*` database name and an unused attachment directory.

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGUSER = 'recovery_operator'
$env:PGDATABASE = 'postgres'
& .\.venv\Scripts\python.exe scripts\recovery.py --age 'C:\Tools\age\age.exe' --pg-bin 'C:\Program Files\PostgreSQL\17\bin' restore --backup 'D:\Recovery\before-update.age' --identity 'E:\Private\backup-identity.txt' --database support_restore_01 --files 'D:\Recovery\uploads-01'
```

Use the actual archive filename. Confirm the verified manifest, restore the intended database ownership and grants, and review the recovered mail file separately. Reconcile writes since the backup and keep email paused. Point a separately staged installation at the verified recovery copy before switching traffic. Keep the original deployment intact until sign-off.
