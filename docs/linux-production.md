# Linux production with systemd and Caddy

[Project home](../README.md) · [All guides](README.md) · [Production handover](production.md) · [Windows production](windows-production.md)

Run a single HTTPS portal on a dedicated Ubuntu or Debian host. Caddy handles HTTPS and public static files. A systemd service runs the web server, mail and deadline worker, and weekly backups. Use the production commands here instead of the HTTP pilot launchers for native LAN or Docker installations.

| Task | Where to start |
| --- | --- |
| Install on a new host | [Prepare the host](#prepare-a-new-host), then [initialise and run](#initialise-and-run) |
| Move an existing portal | [Rehearse a restore](production.md#rebuild-and-release-checks), prepare the new host, then [verify the restored database](#existing-portal) |
| Maintain a running service | [Health, logs and backups](#operation-and-recovery) · [Update](#update-a-compatible-release) · [Rollback](#rollback-and-failed-switches) |
| Manage separate hosted web and mail launchers | [Group existing hosted launchers](deployment-layout.md#group-existing-hosted-linux-launchers) |

Keep the existing server active until an approved cutover. Rehearse on an isolated copy, with mail paused and no connection to production inboxes.

## Prepare a new host

### Check the prerequisites

Use systemd, GNU coreutils, util-linux, POSIX ACLs, Python 3.12, PostgreSQL with matching client tools, age and Caddy 2. Adapt package versions to your distribution.

1. Assign a dedicated DNS name and arrange HTTPS access to Caddy. The example assumes Caddy is the only proxy, with public TCP ports 80 and 443 available for [automatic HTTPS](https://caddyserver.com/docs/automatic-https). Keep the database and application listener private. Use an isolated host if untrusted local users could connect directly to Waitress.
2. Install the prerequisites using the distribution's trusted packages or [Caddy's installation guide](https://caddyserver.com/docs/install). Check `python3.12 -m venv --help`, `pg_dump --version`, `age --version`, `caddy version` and `setfacl --version`. Ensure PostgreSQL starts at boot. This guide uses the packaged `caddy` account.
3. Choose the database and backup identity for this portal.

**New portal.** [Create a dedicated database and login](native-install.md#2-create-a-database-for-the-portal). On a separate secure machine, generate the recovery identity with `age-keygen -o backup-identity.txt`. Export its public recipient with `age-keygen -y backup-identity.txt > backup-recipient.txt`. Transfer only the public file to the host.

**Existing portal.** Keep the original Django secret, backup identity and public recipient. Verify the matched backup of the database, private uploads and saved mail settings before continuing.

### Create the service account and directories

Run the following once on a new host. Stop if an account, link, directory or file is already in use. Use separate administrator and service identities.

```sh
sudo useradd --system --user-group --home-dir /var/lib/ticket-portal --shell /usr/sbin/nologin ticket-portal
sudo install -d -o root -g root -m 0755 /opt/ticket-portal /opt/ticket-portal/releases
sudo install -d -o root -g ticket-portal -m 0750 /etc/ticket-portal
sudo install -d -o ticket-portal -g ticket-portal -m 0700 /var/lib/ticket-portal
sudo install -d -o ticket-portal -g ticket-portal -m 0700 /var/lib/ticket-portal/attachments /var/lib/ticket-portal/tmp /var/lib/ticket-portal/staticfiles
sudo setfacl -m u:caddy:--x /var/lib/ticket-portal
sudo setfacl -m u:caddy:r-x,d:u:caddy:r-x /var/lib/ticket-portal/staticfiles
```

### Prepare the release and configuration

Place a reviewed release under `/opt/ticket-portal/releases/v1` with `manage.py` at its root. Keep all release files and the virtual environment administrator-owned and read-only to the service. Build each environment at its final path. The following assumes a trusted checkout and pinned dependencies. The `backup-recipient.txt` source is in your current directory outside the release.

```sh
release=/opt/ticket-portal/releases/v1
sudo python3.12 -m venv "$release/.venv"
sudo "$release/.venv/bin/python" -m pip install -r "$release/requirements.txt"
sudo ln -sT "$release" /opt/ticket-portal/current
sudo install -o root -g ticket-portal -m 0640 backup-recipient.txt /etc/ticket-portal/backup-recipient.txt
sudo install -o root -g ticket-portal -m 0640 "$release/deploy/linux/production.env.example" /etc/ticket-portal/production.env
sudoedit /etc/ticket-portal/production.env
```

Edit only the external file at `/etc/ticket-portal/production.env`. Use literal `KEY=value` lines without quotes or shell substitution.

| Setting | Value to check |
| --- | --- |
| `DJANGO_ALLOWED_HOSTS`, `PORTAL_BASE_URL` | One lowercase DNS name and its matching HTTPS origin on port 443, without a trailing slash |
| `DJANGO_SETTINGS_MODULE`, `DJANGO_TRUST_PROXY_SSL` | Keep `config.production` and `1` for the trusted proxy |
| `DJANGO_SECRET_KEY`, `DJANGO_TIME_ZONE` | Keep the original secret for an existing portal. For a new portal generate one privately with `python3.12 -c "import secrets; print(secrets.token_urlsafe(64))"`. Set the correct time zone. |
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` | The intended private PostgreSQL connection |
| `PORTAL_PG_BIN`, `PORTAL_BACKUP_AGE`, `PORTAL_BACKUP_RECIPIENTS` | Absolute paths to the matching client tools directory, age executable and public recipient file |
| `PORTAL_PORT`, `PORTAL_STATE_DIR`, `PRIVATE_ATTACHMENT_ROOT` | An unused loopback port and persistent storage. The optional upload override must point to the correct private directory. |
| `PORTAL_MAIL_PAUSED=1` | Keep the host pause in effect throughout rehearsal. |

The packaged service expects the paths above. If relocating storage, update the installed unit’s writable paths, temporary directory and Caddy’s static root together.

## Initialise and run

### Define the portal command

From a shell with access to the approved installation, define this helper for the current session. It always runs portal commands as the service account from the current release.

```sh
portal() (
    cd /opt/ticket-portal/current || exit 1
    sudo -u ticket-portal .venv/bin/python -B -m deploy.production --config /etc/ticket-portal/production.env "$@"
)
```

Repeat this definition in each new shell. **Choose one database path below.** Stop if a command fails or if the database identity is uncertain.

### New portal

Use an empty database only. `initialize` applies migrations and publishes static assets. `admin` creates the first administrator.

```sh
portal initialize
portal admin
```

Continue to [install the service](#install-the-service).

### Existing portal

1. Restore the matching database and private uploads in isolation. Give the service account the required ownership. Retain the original secret.
2. Verify the recovered mail settings privately before placing them in `/var/lib/ticket-portal/mail-settings.json`. Keep mail paused.
3. Run `portal verify`. If the schema matches, run `portal publish` to replace the managed static assets. If it differs, stop and review migrations on a restored copy.

### Install the service

Install the [unit](../deploy/linux/ticket-portal.service.example) once. It starts the existing supervisor at boot. The supervisor handles web, mail, deadlines and weekly backups.

Use the same shell as the release preparation step, with `$release` set to the approved directory.

```sh
sudo install -m 0644 "$release/deploy/linux/ticket-portal.service.example" /etc/systemd/system/ticket-portal.service
sudo systemd-analyze verify /etc/systemd/system/ticket-portal.service
sudo systemctl daemon-reload
sudo systemctl enable --now ticket-portal.service
```

### Configure Caddy and check HTTPS

Use the [Caddy site template](../deploy/linux/Caddyfile.example) on this dedicated Linux host. Copy its site block into the administrator-managed Caddy configuration. Set the domain, static root and loopback port to match the external settings. Preserve other sites. Caddy serves only `/static/` directly and [forwards the public host, scheme and client address](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) to Waitress. Additional proxies require a separate trust review.

```sh
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now caddy
sudo systemctl reload caddy
portal check
```

**Acceptance check.** Confirm the certificate, sign in and test a private upload. Review **Settings → Communications → Email**, the saved HTTPS address, sender and recipients. Complete the [handover checks](production.md#rebuild-and-release-checks) before routing live traffic. Only after acceptance, set `PORTAL_MAIL_PAUSED` to `0` in the external file and restart the portal. Test delivery only with approved recipients.

## Operation and recovery

Use the [portal command](#define-the-portal-command) in the current shell. These procedures apply to systemd. Hosts with separate web and mail launchers and a shared environment can use the [shared administration layout](deployment-layout.md) and its [grouped launchers with automatic link refresh](deployment-layout.md#group-existing-hosted-linux-launchers).

| Task | Action and expected result |
| --- | --- |
| Check service and application | Run `sudo systemctl status ticket-portal` and `portal check`. Exit 0 confirms the login page, CSS, database and worker. Exit 75 indicates a scheduled backup. Check again after maintenance. |
| Stop or start | Use `sudo systemctl stop ticket-portal` or `sudo systemctl start ticket-portal`. A normal stop lasts until the next start or reboot. |
| Keep the service off during extended maintenance | Use `sudo systemctl disable --now ticket-portal`. When ready, re-enable automatic startup with `sudo systemctl enable --now ticket-portal.service` and check health. |
| Investigate a failure | Check `sudo journalctl -u ticket-portal` and the private `/var/lib/ticket-portal/logs` folder. |

### Protect the backups

Sign in as a superuser at the HTTPS address for [database checks, downloads and restores](../README.md#database-and-backups). Keep encrypted copies from `/var/lib/ticket-portal/backups` off-host. Weekly retention keeps ten successful archives. `portal backup` creates a separate deployment archive.

Protect the configuration separately and keep the recovery identity off the server. Rehearse [isolated recovery](production.md#rebuild-and-release-checks) before an upgrade.

### Update a compatible release

Prepare a new root-owned `/opt/ticket-portal/releases/v2` with its own virtual environment and requirements. Use only the environment creation and dependency installation steps from [release preparation](#prepare-the-release-and-configuration). Never recreate the configuration, database, keys or current link during an update.

The switch refuses pending migrations and database migrations unknown to the target. Review and rehearse schema changes separately. Run the following from the trusted installation during an approved maintenance window.

```sh
sudo sh /opt/ticket-portal/current/deploy/linux/release.sh update v2
```

The script verifies schema compatibility, stops only the portal, backs up the current data, publishes assets and changes the release link. It waits for a fresh worker and a successful HTTPS check. Exit 75 means a scheduled backup is in progress. Check again after maintenance.

### Rollback and failed switches

If a switch fails after stopping the service, `/etc/ticket-portal/maintenance` prevents startup on reboot. Inspect `readlink -e /opt/ticket-portal/current` and the logs. Leave the guard in place until you have verified the active release, schema, backup and assets.

- **Before the link changes**, fix the cause and retry the intended update.
- **After the link changes**, if startup fails, return to the previous compatible release using the rollback command below.
- **If the schema is incompatible**, restore to a new database in isolation and reconcile newer writes before switching traffic.

```sh
sudo sh /opt/ticket-portal/current/deploy/linux/release.sh rollback
```

A code rollback retains current data. Run `portal check` and verify the active link and access to a private attachment before returning the portal to service.
