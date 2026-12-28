# Linux production with systemd and Caddy

[Production checklist](production.md) · [Windows production](windows-production.md) · [Local and Docker](../README.md)

These instructions use a dedicated Ubuntu or Debian host with systemd, GNU coreutils, util-linux, POSIX ACLs, Python 3.12, PostgreSQL and matching client tools, age, and Caddy 2. Adapt package versions to your distribution. Keep any existing server active until a separate cutover has been approved. The native LAN and Docker launchers use HTTP pilot settings. Use the production commands below for this installation.

## Prepare a new host

1. Assign a dedicated DNS name and arrange HTTPS access to Caddy. The example assumes Caddy is the only proxy, with public TCP ports 80 and 443 available for [automatic HTTPS](https://caddyserver.com/docs/automatic-https). Keep the database and application listener private. Use an isolated host if untrusted local users could connect directly to Waitress.
2. Install the prerequisites using the distribution's trusted packages or [Caddy's installation guide](https://caddyserver.com/docs/install). Check `python3.12 -m venv --help`, `pg_dump --version`, `age --version`, `caddy version` and `setfacl --version`. Ensure PostgreSQL starts at boot. This guide uses the packaged `caddy` account.
3. For a new installation, [create a dedicated database and login](native-install.md#2-create-a-database-for-the-portal). Generate a backup identity on a separate secure machine with `age-keygen -o backup-identity.txt`. Export its public recipient with `age-keygen -y backup-identity.txt > backup-recipient.txt`. Transfer only the public file. For an existing portal preserve its identity and matched backup.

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

Edit only the external file. Set a real DNS hostname, matching HTTPS origin, time zone, PostgreSQL connection, client bin directory, age executable and a unique Django secret. Generate a new secret privately with `python3.12 -c "import secrets; print(secrets.token_urlsafe(64))"` only for a new portal. Use literal `KEY=value` lines without quotes or shell substitution. Keep `PORTAL_MAIL_PAUSED=1` through the rehearsal. The packaged service expects the paths above. If relocating storage, update the installed unit's writable paths, temporary directory and Caddy's static root together.

## Initialise and run

From a shell with access to the approved installation, define this helper for the current session. It always runs portal commands as the service account from the current release.

```sh
portal() (
    cd /opt/ticket-portal/current || exit 1
    sudo -u ticket-portal .venv/bin/python -B -m deploy.production --config /etc/ticket-portal/production.env "$@"
)
portal initialize
portal admin
```

`initialize` requires an empty database. It applies migrations and publishes static assets. `admin` creates the first administrator. For an existing installation, restore the matching private data in isolation, set ownership for the service account and use `portal verify` followed by `portal publish` instead. Keep the original secret. Verify any recovered mail settings privately before placing them in `/var/lib/ticket-portal/mail-settings.json`.

Install the [unit](../deploy/linux/ticket-portal.service.example) once. It starts the existing supervisor at boot. The supervisor handles web, mail, deadlines and weekly backups.

```sh
sudo install -m 0644 "$release/deploy/linux/ticket-portal.service.example" /etc/systemd/system/ticket-portal.service
sudo systemd-analyze verify /etc/systemd/system/ticket-portal.service
sudo systemctl daemon-reload
sudo systemctl enable --now ticket-portal.service
```

Use the [Caddy site template](../deploy/linux/Caddyfile.example) on this dedicated Linux host. Copy its site block into the administrator-managed Caddy configuration. Set the domain, static root and loopback port to match the external settings. Preserve other sites. Caddy serves only `/static/` directly and [forwards the public host, scheme and client address](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) to Waitress. Additional proxies require a separate trust review.

```sh
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable --now caddy
sudo systemctl reload caddy
portal check
```

Check the certificate, sign in and test a private upload. Review **Settings → Email** and the saved HTTPS address. After acceptance, change `PORTAL_MAIL_PAUSED` to `0` in the external file and restart the portal. Test only with approved recipients.

## Operation and recovery

For routine [database checks, downloads and restores](../README.md#database-and-backups), sign in as a superuser at the HTTPS address. Keep the original recovery key separate from the server. Use the release procedure below for upgrades and rollback.

For a hosted Linux installation that uses separate web and mail launchers with a shared environment, see the [shared administration layout](deployment-layout.md) and [grouped launchers with automatic link refresh](deployment-layout.md#group-existing-hosted-linux-launchers). The systemd procedure below applies to the installation described in this guide.

- Run `sudo systemctl status ticket-portal` and `portal check`. A check of the login page, CSS, database and worker returns zero when healthy. Exit 75 indicates a scheduled backup. Check again after maintenance.
- Use `sudo systemctl stop ticket-portal` or `sudo systemctl start ticket-portal`. A normal stop lasts until the next start or reboot. Use `sudo systemctl disable --now ticket-portal` for extended maintenance. See `sudo journalctl -u ticket-portal` and the private `/var/lib/ticket-portal/logs` folder.
- Keep encrypted copies from `/var/lib/ticket-portal/backups` off-host. Weekly retention keeps ten successful archives. `portal backup` creates a separate deployment archive. Preserve the configuration and recovery identity separately. Rehearse [isolated recovery](production.md#rebuild-and-release-checks) before an upgrade.

Prepare a new root-owned `/opt/ticket-portal/releases/v2` with its own virtual environment and requirements, as above. Never re-create the configuration, database, keys or current link during an update. Run one of these commands from the trusted installation.

```sh
sudo sh /opt/ticket-portal/current/deploy/linux/release.sh update v2
```

The switch verifies schema compatibility, stops only the portal, backs up the current data, publishes assets, changes the release link and waits for a fresh worker and successful HTTPS check. It refuses pending migrations and unknown database migrations. Review and rehearse schema changes separately.

To return to the previous compatible release after the link has changed, run the following.

```sh
sudo sh /opt/ticket-portal/current/deploy/linux/release.sh rollback
```

If the switch fails after stopping, `/etc/ticket-portal/maintenance` keeps the portal from starting on reboot. Inspect `readlink -e /opt/ticket-portal/current` and the logs. For a failure before the switch, repair the cause and retry the intended update. For a failed startup after the switch, use rollback. Never remove the guard until you have verified the active release, schema, backup and assets. A code rollback retains current data. A database restore requires a new database and reconciliation of newer writes.
