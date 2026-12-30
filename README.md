# Ticket Support System

[Install](#set-up-a-new-portal) · [Open or stop](#start-or-stop-an-existing-installation) · [Check the database](#check-the-database) · [Back up](#back-up-and-download) · [Restore](#restore-a-backup) · [Guides](#choose-a-guide) · [Directory](#where-to-find-things)

Customers submit cases and confirm solutions. Support teams assign work, reply to customers and keep private notes.

**Customers and support staff** only need a browser. Open the address your administrator gave you, sign in and change your temporary password when prompted. Bookmark the address for next time.

**Installing on Windows?** Start with [Docker](#install-with-docker) or [install without Docker](#install-without-docker). The [Windows setup preview](#test-the-windows-setup-preview) is for a disposable test PC only.

**Already have cases?** A GitHub clone contains the application code. Your database, uploads, configuration and recovery key stay on the host. Follow the [handover](docs/maintenance.md#handover) or [update instructions](docs/maintenance.md#updates) before moving or replacing an installation.

## Set up a new portal

**You can finish setup on one computer.** Create the administrator, try a case and verify a backup before deciding who else should connect. No public address, domain, tunnel, email server or GitHub account is required to operate the local portal. Setup downloads may need internet access.

For Docker or native installation, choose **Code → Download ZIP** from [this repository](https://github.com/blaster3618/ticket-managing-system) or clone it. Extract into a private, writable folder on a computer that can stay on during use. Start in the folder containing `manage.py` and `compose.yaml`.

| Host and intended use | Installation | First administrator |
| --- | --- | --- |
| Windows, macOS or Linux with Docker | [Docker](#install-with-docker) | Use the setup code in the browser |
| Windows, macOS or Linux with your own PostgreSQL service | [Native](#install-without-docker) | Run `createsuperuser` during setup |

The standard launchers initially serve [this computer](http://127.0.0.1:8080/). There is no default administrator password.

### Install with Docker

1. Install Docker with Linux containers and Compose on [Windows](https://docs.docker.com/desktop/setup/install/windows-install/), [macOS](https://docs.docker.com/desktop/setup/install/mac-install/) or [Linux](https://docs.docker.com/engine/install/). The first build needs internet access.
2. **Windows** — Double-click **Open Ticket Support System.bat** in the project folder. It can start Docker Desktop from its standard location. **macOS or Linux** — Start Docker, run `sh ./launchers/start-portable.sh` in the project folder and open [the local portal](http://127.0.0.1:8080/).
3. On the host, select **Create first administrator**. Open `.portable/first-admin.txt` and paste its code into **Setup code**. Enter a username, email and password, confirm the password and select **Create administrator**. Sign in.
4. Save a private copy of `.portable/backup-identity.txt` separately from your backups. This is the recovery key. The setup code cannot restore data.
5. [Test the portal](#check-your-first-case) and [download a backup](#back-up-and-download) that includes your administrator account.

The setup link appears only before the first account exists, on the host at [127.0.0.1](http://127.0.0.1:8080/) or [localhost](http://localhost:8080/), or over HTTPS. If you already see **Sign in**, check which installation you opened. Two clones on the same Docker engine can share the same volumes. Use [separate storage for a recovery test](docs/maintenance.md#docker-transfer).

<details>
<summary>Docker startup checks and terminal alternative</summary>

With Docker running, Windows operators can use `launchers\start-portable.bat`. Check `docker info`, `docker compose version` and `docker compose ps`. Both `app` and `db` should be healthy. To create the first administrator from a terminal on an empty database, run `docker compose exec app python manage.py createsuperuser`.

</details>

### Install without Docker

1. [Prepare the host](docs/native-install.md#1-prepare-the-host) with Python 3.12, PostgreSQL and its client tools, `age` and `age-keygen`. [Create a dedicated database and login](docs/native-install.md#2-create-a-database-for-the-portal).
2. Follow the [Windows](docs/native-install.md#windows) or [macOS and Linux](docs/native-install.md#macos-and-linux) steps to install dependencies, save private settings, create the backup keys, apply migrations and run `createsuperuser`.
3. On Windows, double-click **Open Ticket Support System.bat**. On macOS or Linux, run `sh ./launchers/start-local.sh`. Leave the launcher open and [test the portal](#check-your-first-case). Windows can also [start automatically after sign-in](docs/native-install.md#optional-windows-startup).

### Test the Windows setup preview

Use a **clean Windows x64 test PC or VM** with the Microsoft Visual C++ x64 runtime. The unsigned preview has not completed clean-PC qualification. Keep it away from an existing portal or real company data.

1. Open [Portal checks](https://github.com/blaster3618/ticket-managing-system/actions/workflows/checks.yml) while signed in to GitHub. Select a successful `master` run and download its **TicketSupport** preview artifact within seven days. Extract it to a new folder.
2. In PowerShell in that folder, run `Get-FileHash .\TicketSupportSetup-0.5.0-preview-x64.exe -Algorithm SHA256`. Compare the full hash with `SHA256SUMS.txt`. Stop if they differ. This checks file integrity only. The preview is unsigned.
3. From an ordinary Windows session, double-click the verified setup file and review the administrator prompt. Choose **New installation with an empty database** only on the clean test machine. Keep port **8080** if free. Startup at sign-in is optional.
4. Open **Ticket Support System** from the Start menu. Choose **Copy code and open setup**, paste the code and create the first administrator. Sign in at `http://127.0.0.1:8080/` using the port you chose.
5. [Verify a backup](#back-up-and-download) and keep a separate copy of `C:\ProgramData\Ticket Support System\Recovery\backup-identity.txt`. The program files and company data are separate. This preview accepts connections only on the host.

## Choose access later

Keep the portal local, enable [trusted LAN access](docs/maintenance.md#network-access), or plan [public HTTPS access](docs/production.md) separately. A change of access should preserve the existing database, uploads and recovery keys. Take and verify a backup before moving to another deployment. Never forward the local HTTP or PostgreSQL port to the internet.

### Windows Server with IIS

Follow the [Windows production guide](docs/windows-production.md) in elevated PowerShell. Prepare the release, service account, PostgreSQL, private configuration, IIS site and HTTPS certificate. For an empty database, run the guide’s `initialize` and `admin` commands. [Install the startup task](docs/windows-production.md#5-install-automatic-startup), start the service and run `check-production.ps1`. Test the public HTTPS address. Existing [YARP installations](docs/windows-production.md#existing-yarp-installations) have separate instructions.

### Linux with systemd and Caddy

Follow the [Linux production guide](docs/linux-production.md) to prepare a dedicated host, DNS, PostgreSQL, backup recipient, service account and release. For an empty database, run [`portal initialize` and `portal admin`](docs/linux-production.md#initialise-and-run). Enable the systemd unit, configure Caddy for HTTPS, run `portal check` and test the public address.

## Check your first case

1. Sign in as the administrator at [the local address](http://127.0.0.1:8080/) or your configured address. Open **Settings → Administration → Accounts, roles and groups**. Follow the [administrator guide](docs/administrator.md) to create a test group, company, staff and customer accounts. Email can wait.
2. Use separate browser profiles on the same computer to test each role. If connecting from another device later, use the configured LAN or HTTPS address. `127.0.0.1` always points to the device you are using.
3. Submit a test case as a customer. Have a staff member claim it and propose a solution. Confirm the solution as the customer and check that the case shows **Closed**. Use test mailboxes if email is enabled.

## Start or stop an existing installation

On Windows, **Open Ticket Support System.bat** reopens a running local portal. When both native and Docker are configured and stopped, choose **1** for Native or **2** for Docker. They have separate databases. To change the remembered choice, stop the portal and delete `.local/open-mode.txt`.

| Installation | Start on the host | Stop |
| --- | --- | --- |
| Docker on Windows | Double-click **Open Ticket Support System.bat** | `docker compose down` |
| Docker on macOS or Linux | `sh ./launchers/start-portable.sh` | `docker compose down` |
| Native Windows | Double-click **Open Ticket Support System.bat** for this computer or `launchers\start-local.bat` for trusted LAN access | Ctrl+C in the launcher |
| Native Windows with [automatic startup](docs/native-install.md#optional-windows-startup) | Sign in to the configured account and wait 30 seconds | [End the scheduled task](docs/maintenance.md#windows-sign-in-task) |
| Native macOS or Linux | `sh ./launchers/start-local.sh` for this computer or [enable LAN access](docs/maintenance.md#network-access) | Ctrl+C in the launcher |
| [Windows production](docs/windows-production.md#daily-operation) | At boot before sign-in, or use `start-production.ps1` with the host configuration | `stop-production.ps1` with the same configuration. The stop persists across reboots. |
| [Linux production](docs/linux-production.md#operation-and-recovery) | At boot or `sudo systemctl start ticket-portal` | `sudo systemctl stop ticket-portal` |

Closing the browser leaves the portal running. Run local commands in the project folder. **Never add `-v` or `--volumes` to a routine Docker stop.** It deletes stored data. The email worker, deadline checks and automatic backups need the portal running.

## Database and backups

Sign in as a **superuser**. Open **Settings → Administration → Database and backups**. On the host using the default port, you can [open the database page directly](http://127.0.0.1:8080/settings/database/). The following steps use the browser.

### Check the database

Select **Check again**. Confirm the connected PostgreSQL database name, size and counts of cases and users. Check the latest backup date, size and **Checksum verified** status. A checksum confirms the archive is unchanged. [Test a restore on an isolated installation](docs/maintenance.md#restore-through-the-portal) to check that the key works.

### Back up and download

Normal changes save as you work. The running portal also backs up every seven days and keeps the ten latest successful managed copies, including manual and safety backups.

1. Select **Back up now**. Wait for the success message and check the new date. The portal may briefly pause while it saves the database, attachments and saved mail settings.
2. Select **Download** beside that date. Copy the encrypted `.age` file to secure storage off the host.
3. Keep the **original recovery key** in a separate secure location. A new key cannot open an old backup. Preserve the host configuration separately.

| Installation | Where to find the matching private key |
| --- | --- |
| [Windows with separate data](docs/maintenance.md#separate-windows-data) | `Recovery/backup-identity.txt` under the data folder for native backups, `Docker/backup-identity.txt` for Docker backups |
| Docker with project-local settings | `.portable/backup-identity.txt` |
| Native with project-local settings | `.local/stage6/backup-identity.txt` |
| Windows or Linux production | Ask the operator who holds the off-host `backup-identity.txt`. The public recipient file cannot restore data. |

### Restore a backup

**Restoring replaces accounts, passwords, cases and database settings with the saved versions. Everyone is signed out.** Schedule downtime, stop new work and download a current backup first. Use a trusted archive from the same application version and make sure you know an administrator login that worked on the backup date.

1. Open the portal on the host at [127.0.0.1](http://127.0.0.1:8080/) or use HTTPS. Return to **Settings → Administration → Database and backups**. Restore controls are hidden over ordinary LAN HTTP.
2. Choose **Restore** beside a verified date, or **Restore from file** and select a downloaded `.age` file. On a new computer, first install the portal and create its first administrator. Keep the original portal offline during the move.
3. Select the original `backup-identity.txt`, enter your **current** administrator password and type `RESTORE`. Select **Restore database** once and wait. The portal makes a safety backup and checks records and attachments before applying the restore.
4. Sign in with the **restored** administrator credentials. Check the counts, permissions, a recent case and an attachment. Automatic email stays off. Review the current host’s settings and pending deliveries in **Settings → Email** before enabling it again.

To undo a restore, use the safety backup and the destination host’s key. If the portal cannot start, the safety backup fails or the upload is too large, follow the [recovery guide](docs/maintenance.md#restore-through-the-portal), [Windows restore](docs/maintenance.md#windows-restore), [Docker transfer](docs/maintenance.md#docker-transfer) or [production rebuild checklist](docs/production.md#rebuild-and-release-checks).

## Choose a guide

| I want to… | Guide |
| --- | --- |
| Submit a case or confirm a solution | [Customer](docs/customer.md) |
| Claim cases, reply and hand over work | [Support](docs/support.md) · [Case lifecycle](docs/case-lifecycle.md) |
| Manage accounts, permissions, email or policies | [Administrator](docs/administrator.md) |
| Move, update or troubleshoot an installation | [Maintenance and handover](docs/maintenance.md) · [Troubleshooting](docs/maintenance.md#troubleshooting) |
| Maintain an existing managed deployment | [Shared directory layout](docs/deployment-layout.md) · [Group hosted Linux launchers](docs/deployment-layout.md#group-existing-hosted-linux-launchers) · [Refresh Windows links](docs/deployment-layout.md#automatic-refresh-on-managed-windows-hosts) |
| Work on code or interpret exports | [Developer](docs/developer.md) · [Reporting data dictionary](docs/data-dictionary.md) |

## Where to find things

| Purpose | Location |
| --- | --- |
| Open the portal | [Open Ticket Support System.bat](Open%20Ticket%20Support%20System.bat) in the project root · [launchers/](launchers/) for native and Docker scripts |
| Read the guides | [docs/](docs/) |
| Install or manage a release | [compose.yaml](compose.yaml) · [Docker](deploy/docker/) · [Windows](deploy/windows/) · [Linux](deploy/linux/) · [Managed layouts](deploy/layout/) |
| Run workers, backups and recovery | [scripts/](scripts/) · [Operational tests](scripts/tests/) |
| Change application features | [accounts/](accounts/) · [tickets/](tickets/) · [mail_integration/](mail_integration/) |
| Find Django settings, routes and commands | [config/](config/) · [manage.py](manage.py) |
| Edit pages, emails and browser assets | [templates/](templates/) · [static/](static/) |

**Private host files** live outside Git. Preserve the [Windows data folder and its pointers](docs/maintenance.md#separate-windows-data), `.local/`, `.portable/`, `private-attachments/` where present, and any external database, volumes and production configuration when upgrading. Keep credentials, keys and backups out of the repository.
