# Ticket Support System

[Install](#set-up-a-new-portal) · [Start or stop](#start-or-stop-an-existing-installation) · [Back up or restore](#database-and-backups) · [Troubleshoot](docs/maintenance.md#troubleshooting) · [All guides](docs/README.md)

Customers submit cases, follow replies and confirm solutions. Support teams assign work, share private notes and track each case through to closure. Administrators manage access, email, policies and recovery.

**Using an existing portal?** Open the address your administrator supplied in a browser. Sign in and change your temporary password if prompted. Start with the [customer guide](docs/customer.md), [support guide](docs/support.md) or [administrator guide](docs/administrator.md).

> [!IMPORTANT]
> **Keeping existing cases?** A copy of this repository contains the software. Preserve the database, private uploads, configuration, backups and recovery keys before changing hosts or versions. Follow [handover](docs/maintenance.md#handover) or [updates](docs/maintenance.md#updates).

## Set up a new portal

Start on one computer. You can complete setup, try a case and verify recovery before choosing how anyone else will connect. Local operation requires no domain, tunnel, email server or GitHub account. Initial downloads may need internet access.

| Choose a route | What you need | First administrator |
| --- | --- | --- |
| [Docker](#install-with-docker) | Windows, macOS or Linux with Docker and Compose | Enter the setup code in the browser |
| [Native](#install-without-docker) | Windows, macOS or Linux with your own Python and PostgreSQL installation | Run `createsuperuser` during setup |
| [Windows setup preview](#test-the-windows-setup-preview) | A disposable Windows x64 PC or VM and synthetic data | Copy the code from the installed launcher |

For Docker or native setup, use **Code → Download ZIP** on [GitHub](https://github.com/blaster3618/ticket-managing-system) or clone the repository. Extract it into a private, writable folder on the host. Run commands in the folder containing `manage.py` and `compose.yaml`. There is no default administrator password.

### Install with Docker

1. Install Docker with Linux containers and Compose on [Windows](https://docs.docker.com/desktop/setup/install/windows-install/), [macOS](https://docs.docker.com/desktop/setup/install/mac-install/) or [Linux](https://docs.docker.com/engine/install/). Connect to the internet for the first build.
2. **Windows** — Double-click **Open Ticket Support System.bat**. It can start Docker Desktop from its standard location. **macOS or Linux** — Start Docker and run `sh ./launchers/start-portable.sh`.
3. On the host, open [the local portal](http://127.0.0.1:8080/) and select **Create first administrator**. Paste the code from `.portable/first-admin.txt` into **Setup code**. Enter a username, email and password. Confirm the password, select **Create administrator** and sign in.
4. Store a private copy of `.portable/backup-identity.txt` separately from your backups. This key opens encrypted backups. The setup code cannot restore them.
5. [Test a case](#check-your-first-case) and [download a backup](#back-up-and-download) that includes your first administrator.

<details>
<summary>Docker startup checks and missing setup link</summary>

On Windows, try `launchers\start-portable.bat` with Docker running. Check `docker info`, `docker compose version` and `docker compose ps`. Both `app` and `db` should be healthy.

The setup link appears only before the first account exists, on [127.0.0.1](http://127.0.0.1:8080/), [localhost](http://localhost:8080/) or HTTPS. If you only see **Sign in**, check which installation you opened. Two clones on one Docker engine can share [the same volumes](docs/maintenance.md#docker-transfer). On a confirmed empty database, you can also run `docker compose exec app python manage.py createsuperuser`.

</details>

### Install without Docker

Follow the [native installation guide](docs/native-install.md) to prepare Python 3.12, PostgreSQL and its client tools, `age` and `age-keygen`. Create a dedicated database and login. Complete the [Windows](docs/native-install.md#windows) or [macOS and Linux](docs/native-install.md#macos-and-linux) steps to configure the environment, generate backup keys, apply migrations and create the first administrator.

### Test the Windows setup preview

Use the [clean Windows PC checklist](docs/windows-preview.md) to download and verify the unsigned installer, test setup and sign-in, and rehearse recovery with synthetic cases. The preview serves only the test computer. Keep it away from working portals and company data.

## Check your first case

1. Open [the local portal](http://127.0.0.1:8080/) or your configured address. As administrator, open **Settings → Administration → Accounts, roles and groups**. [Set up a test group, company, support account and customer](docs/administrator.md).
2. Use separate browser profiles. As the [customer](docs/customer.md), submit a case. As [support](docs/support.md), claim it, add a private note and propose a solution.
3. Return to the customer view. Verify the note is hidden, confirm the solution and check the case shows **Closed**. See the [case lifecycle](docs/case-lifecycle.md) for the other outcomes.

## Choose access later

Keep access on the host, allow [trusted LAN access](docs/maintenance.md#network-access) where supported or plan [public HTTPS](docs/production.md). On another device, use the host’s LAN or HTTPS address. `127.0.0.1` always points to the device you are using. Never forward a local HTTP or PostgreSQL port to the internet.

### Windows Server with IIS

The [Windows production guide](docs/windows-production.md) covers the service account, database, IIS, HTTPS, [startup before sign-in](docs/windows-production.md#5-install-automatic-startup), health checks and [existing YARP hosts](docs/windows-production.md#existing-yarp-installations).

### Linux with systemd and Caddy

The [Linux production guide](docs/linux-production.md) covers DNS, PostgreSQL, backup keys, [initialisation](docs/linux-production.md#initialise-and-run), systemd, HTTPS and recovery.

## Start or stop an existing installation

On Windows, **Open Ticket Support System.bat** reopens a running local portal. When both native and Docker are configured and stopped, choose **1** for Native or **2** for Docker. They have separate databases. To choose again, stop the portal and remove only the preference file. Its location is `.local/open-mode.txt` or `Configuration/open-mode.txt` under [separate Windows data](docs/maintenance.md#separate-windows-data).

| Installation | Start on the host | Stop |
| --- | --- | --- |
| Docker on Windows | Double-click **Open Ticket Support System.bat** | `docker compose down` |
| Docker on macOS or Linux | `sh ./launchers/start-portable.sh` | `docker compose down` |
| Native Windows | Double-click **Open Ticket Support System.bat** for this computer or `launchers\start-local.bat` for trusted LAN access | Ctrl+C in the launcher |
| Native Windows with [automatic startup](docs/native-install.md#optional-windows-startup) | Sign in to the configured account and wait 30 seconds | [End the scheduled task](docs/maintenance.md#windows-sign-in-task) |
| Native macOS or Linux | `sh ./launchers/start-local.sh` for this computer or [enable LAN access](docs/maintenance.md#network-access) | Ctrl+C in the launcher |
| Windows preview on a test PC | **Ticket Support System** in the Start menu or optional sign-in startup | [Stop for maintenance](docs/windows-preview.md#stop-for-maintenance) |
| [Windows production](docs/windows-production.md#daily-operation) | At boot before sign-in, or use `start-production.ps1` with the host configuration | `stop-production.ps1` with the same configuration. The stop persists across reboots. |
| [Linux production](docs/linux-production.md#operation-and-recovery) | At boot or `sudo systemctl start ticket-portal` | `sudo systemctl stop ticket-portal` |

Closing the browser leaves the portal running. Run local commands in the project folder. **Never add `-v` or `--volumes` to a routine Docker stop.** It deletes stored data. The email worker, deadline checks and automatic backups need the portal running.

## Database and backups

Sign in as a **superuser**. Open **Settings → Administration → Database and backups** or use the [local database page](http://127.0.0.1:8080/settings/database/) on the default port.

### Check the database

Select **Check again**. Check the database name and size, case and user counts, latest backup date and **Checksum verified** status. A restore rehearsal on a separate installation confirms that the archive and key work together.

### Back up and download

Select **Back up now**, wait for success and **Download** the new encrypted `.age` file. Store it off the host. Keep the **matching private recovery key** separately and preserve the host configuration. See [key locations, retention and backup checks](docs/maintenance.md#check-and-save-through-the-portal).

### Restore a backup

**A restore replaces current accounts, passwords, cases and settings and signs everyone out.** Stop new work and save a current backup first. Follow the [browser restore procedure](docs/maintenance.md#restore-through-the-portal) on the host or over HTTPS. If the portal cannot start, use the [recovery options](docs/maintenance.md#backups).

## Choose a guide

| Task | Guides |
| --- | --- |
| Work with cases | [Customers](docs/customer.md) · [Support staff](docs/support.md) · [Case lifecycle](docs/case-lifecycle.md) |
| Manage the portal | [Administration](docs/administrator.md) · [Maintenance and handover](docs/maintenance.md) |
| Run a server | [Production planning](docs/production.md) · [Managed directory layout](docs/deployment-layout.md) |
| Develop or report | [Developer guide](docs/developer.md) · [Reporting data dictionary](docs/data-dictionary.md) |

## Where to find things

Use the [guide index](docs/README.md) to find a procedure by task or the [repository map](docs/README.md#repository-map) to locate launchers, deployment files, scripts and application code. Keep credentials, keys and backups outside Git.
