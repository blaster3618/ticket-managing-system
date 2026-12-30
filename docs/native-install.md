# Native installation on Windows, macOS and Linux

[Project home](../README.md) · [All guides](README.md) · [Docker installation](../README.md#install-with-docker) · [Maintenance and recovery](maintenance.md)

Use this guide to run a **new portal without Docker**. The host runs Python, PostgreSQL, the web application, email and deadline processing, and encrypted backups. Other users need only a browser.

[Prepare the host](#1-prepare-the-host) → [Create the database](#2-create-a-database-for-the-portal) → [Windows](#windows) or [macOS and Linux](#macos-and-linux) → [Verify the portal](#4-verify-stop-and-maintain)

> [!IMPORTANT]
> **Existing portal?** Keep its database, uploads, mail settings and keys together. Follow [updates](maintenance.md#updates) or [handover](maintenance.md#handover). Creating an empty database leaves existing cases behind.

## 1. Prepare the host

Download and extract the [project](https://github.com/blaster3618/ticket-managing-system) into a private, writable folder. Open a terminal in the folder containing `manage.py`. Install the following on the host.

| Requirement | Check in a new terminal |
| --- | --- |
| [Python 3.12](https://www.python.org/downloads/) with [venv](https://docs.python.org/3.12/library/venv.html) and pip | `py -3.12 --version` on Windows or `python3.12 --version` on macOS/Linux |
| [PostgreSQL](https://www.postgresql.org/download/) server and matching client tools, e.g. version 17 | `pg_isready -h 127.0.0.1 -p 5432`, `psql --version` and `pg_dump --version` |
| [age and age-keygen](https://github.com/FiloSottile/age#installation) for backup encryption | `age --version` and `age-keygen --version` |

Start PostgreSQL and ensure the tools are on your PATH. Continue when `pg_isready` reports that the server is accepting connections and every version check succeeds. On Windows, include PostgreSQL's `bin` folder and the folder containing both age executables. On Linux you may need the separate Python venv package. Keep the database accessible only to the host.

## 2. Create a database for the portal

As the PostgreSQL administrator, create a dedicated [login](https://www.postgresql.org/docs/17/app-createuser.html) and an empty [database](https://www.postgresql.org/docs/17/app-createdb.html) that it owns. The examples use the administrator `postgres` and the default port 5432. Adapt these to your installation. **Stop if either name already exists.**

Choose a unique password for `support_portal` when prompted. PostgreSQL may ask separately for the administrator's password. If your system uses local administrator authentication, ask the database administrator to perform the first two steps using that local login.

```sh
createuser -h 127.0.0.1 -U postgres --pwprompt support_portal
createdb -h 127.0.0.1 -U postgres --owner=support_portal support_portal
psql -h 127.0.0.1 -U support_portal -d support_portal -c "SELECT current_database(), current_user"
```

**Check the result.** The last command should return `support_portal` for both the database and the user. Keep this database password separate from the portal administrator password you will create later.

## 3. Install the application

Choose [Windows](#windows) or [macOS and Linux](#macos-and-linux). Run each command in order. Stop at the first error. Keep the project private to the operating-system account running the service. The files inside `.local` contain secrets. Never commit them, share them or regenerate them during an update.

### Windows

**A. Create the environment and backup keys.** Run these commands once in PowerShell from the project folder.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
New-Item -ItemType Directory -Path .local\stage6, private-attachments
age-keygen -o .local\stage6\backup-identity.txt
age-keygen -y .local\stage6\backup-identity.txt | Set-Content -Encoding ascii .local\stage6\backup-recipient.txt
.\.venv\Scripts\python.exe -c "import pathlib,secrets; pathlib.Path('.local/django-secret.txt').open('x').write(secrets.token_hex(48))"
```

**B. Save the private configuration.** Use a text editor to save the following as `.local/dev-env.ps1`. Replace `YOUR_DATABASE_PASSWORD` with the password for `support_portal`. Double any single quote in the password inside a PowerShell single-quoted string.

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'support_portal'
$env:PGUSER = 'support_portal'
$env:PGPASSWORD = 'YOUR_DATABASE_PASSWORD'
$env:DJANGO_SECRET_KEY = Get-Content -LiteralPath .local/django-secret.txt
$env:DJANGO_SETTINGS_MODULE = 'config.pilot'
$env:PORTAL_PG_BIN = Split-Path -Parent (Get-Command pg_dump.exe).Source
$env:PORTAL_BACKUP_AGE = (Get-Command age.exe).Source
```

**C. Initialise and launch.** Return to PowerShell. The first command loads the private configuration into this terminal. Keep the space between the two dots.

```powershell
. .\.local\dev-env.ps1
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\launchers\start-local.ps1 -CheckOnly
.\launchers\start-local.ps1
```

If script execution is restricted, use a PowerShell session permitted by your organisation. With `PORTAL_PG_BIN` set, the launcher expects your PostgreSQL service to be running. Earlier bundled Windows installations can keep their existing configuration.

**D. [Verify the portal](#4-verify-stop-and-maintain).** For subsequent starts, double-click **Open Ticket Support System.bat** in the project folder. It starts the configured native portal for this computer only and opens your browser. If Docker is also configured, select **1** for Native when asked. Leave the launcher window open while the portal is in use. You can also run `.\launchers\start-local.ps1` in PowerShell or double-click `launchers\start-local.bat` for trusted LAN access.

#### Optional Windows startup

**Manual startup is the default.** Skip this step to keep starting the portal yourself. Copying the project to another computer leaves its Windows startup settings behind.

To start automatically, first verify the portal manually using [step 4](#4-verify-stop-and-maintain). Stop the manual launcher with Ctrl+C. Sign in as the Windows user who will run the portal. In PowerShell, open the project folder and run **one** command.

| Access after sign-in | Command |
| --- | --- |
| This PC only | `.\scripts\enable-startup.ps1` |
| Other devices on a trusted LAN | `.\scripts\enable-startup.ps1 -Lan` |

The default port is 8080. To change it, append `-Port 18080` to either command. Keep the project in its final folder. If you installed PostgreSQL separately, make sure its Windows service starts automatically.

Setup checks the database, migrations and backup configuration before registering **Ticket Support System - Start at sign-in**. It leaves existing tasks unchanged. The portal starts in the background 30 seconds after this account next signs in. To start it now, use **Run** in [Task Scheduler](maintenance.md#windows-sign-in-task).

Open [the portal](http://127.0.0.1:8080/) on the host once startup finishes. For LAN access, find the current address in the newest `.local/logs/launcher-*.log`. Use your chosen port if you changed it.

### macOS and Linux

**A. Create the environment and backup keys.** Run these commands once in a terminal from the project folder.

```sh
umask 077
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
mkdir -p .local/stage6 private-attachments
age-keygen -o .local/stage6/backup-identity.txt
age-keygen -y .local/stage6/backup-identity.txt > .local/stage6/backup-recipient.txt
.venv/bin/python -c "import pathlib,secrets; pathlib.Path('.local/django-secret.txt').open('x').write(secrets.token_hex(48))"
```

**B. Save the private configuration.** Save the following as `.local/dev-env.sh` in a text editor. Replace `YOUR_DATABASE_PASSWORD` with the password for `support_portal`. Use shell quoting appropriate for your password.

```sh
export PGHOST=127.0.0.1 PGPORT=5432 PGDATABASE=support_portal PGUSER=support_portal
export PGPASSWORD='YOUR_DATABASE_PASSWORD'
export DJANGO_SECRET_KEY="$(cat .local/django-secret.txt)"
export DJANGO_SETTINGS_MODULE=config.pilot
export PORTAL_PG_BIN="$(dirname "$(command -v pg_dump)")"
export PORTAL_BACKUP_AGE="$(command -v age)"
```

**C. Initialise and launch.** Return to the terminal. The second command loads the private configuration into this session.

```sh
chmod 600 .local/dev-env.sh
. ./.local/dev-env.sh
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
sh ./launchers/start-local.sh
```

**D. [Verify the portal](#4-verify-stop-and-maintain).** For subsequent starts, run `sh ./launchers/start-local.sh`. To allow access from the trusted LAN, replace the example address with this host's LAN IPv4 address and run `PORTAL_LAN_HOST=192.168.1.20 sh ./launchers/start-local.sh`.

## 4. Verify, stop and maintain

1. **Sign in on the host.** Open [the local portal](http://127.0.0.1:8080/) using the configured port. Use the account created by `createsuperuser`. If prompted, set a new password. Open [Administration](http://127.0.0.1:8080/admin/) and follow the [administrator guide](administrator.md) to add a group, company and users.
2. **Test a case.** Follow the [first case walkthrough](../README.md#check-your-first-case). Check `.local/logs` for web, worker and backup activity. Email and public access can wait.
3. **Protect the first installation.** In **Settings → Administration → Database and backups**, [check the database and download a backup](maintenance.md#check-and-save-through-the-portal). Store the archive off the host and `.local/stage6/backup-identity.txt` separately. Keep the private environment files safe.
4. **Choose how to connect.** For optional [LAN access](maintenance.md#network-access), use the printed network address on a second device. Allow the web port only on a trusted network. These launchers serve HTTP. Use [production HTTPS](production.md) for public access.

### Stop and restart

Leave the manual launcher open during use. Press **Ctrl+C** to stop the web application and workers. PostgreSQL remains a separate service. For [automatic Windows startup](#optional-windows-startup), use [Task Scheduler](maintenance.md#windows-sign-in-task). Use the [normal launcher](../README.md#start-or-stop-an-existing-installation) to resume work. Running Django's development server alone omits workers and scheduled backups.

### Maintain this installation

Before replacing code, stop writers, reload the private environment and [take a manual backup](maintenance.md#take-a-manual-backup). Verify success. Preserve `.local` and `private-attachments`. Review the [migration checks](developer.md#upgrade-an-existing-database) and follow the [native update procedure](maintenance.md#native-installations) to install requirements, migrate, check and restart. Create the first administrator only once.
