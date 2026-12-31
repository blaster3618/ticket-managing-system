# Ticket Support System

[Install](#set-up-a-new-portal) · [Test a case](#check-your-first-case) · [Fixed IP and LAN](#use-a-fixed-ip-on-a-trusted-lan) · [Optional public HTTPS](#open-the-portal-over-https) · [Start or stop](#start-or-stop-an-existing-installation) · [Back up or restore](#database-and-backups) · [Troubleshoot](docs/maintenance.md#troubleshooting)

Customers submit cases, follow replies and confirm solutions. Support teams assign work, share private notes and track each case through to closure. Administrators manage access, email, policies and recovery.

**Using an existing portal?** Open the address your administrator supplied in a browser. Sign in and change your temporary password if prompted. Start with the [customer guide](docs/customer.md), [support guide](docs/support.md) or [administrator guide](docs/administrator.md).

> [!IMPORTANT]
> **Already running a portal?** [Identify the installation](docs/README.md#identify-an-existing-installation) before launching another copy. Pulling code from GitHub leaves the installed Windows app unchanged. Preserve the database, private uploads, configuration, backups and recovery keys before [moving](docs/maintenance.md#handover) or [updating](docs/maintenance.md#updates).

## Set up a new portal

Start on one computer. You can test the full case workflow without a domain, email server or GitHub account. Initial downloads need internet access.

| Choose a route | What you need | First administrator |
| --- | --- | --- |
| [Docker](#install-with-docker) | Windows, macOS or Linux with Docker and Compose | Enter the setup code in the browser |
| [Native](#install-without-docker) | Windows, macOS or Linux with your own Python and PostgreSQL installation | Run `createsuperuser` during setup |
| [Windows Setup v1.0.0](#install-with-windows-setup) | Windows x64, local storage and permission to approve Setup | Copy the code from the installed launcher |

For Docker or native setup, choose **Code → Download ZIP** on [GitHub](https://github.com/blaster3618/ticket-managing-system) and extract it into a private, writable folder on the host. If you use Git, run these commands from the folder where you want to keep the project.

```sh
git clone https://github.com/blaster3618/ticket-managing-system.git
cd ticket-managing-system
```

Run the setup commands in the folder containing `manage.py` and `compose.yaml`. There is no default administrator password.

### Install with Docker

**Before the first launch**, check whether [the local address](http://127.0.0.1:8080/) already opens a portal. The Windows launcher reopens a running portal on that port, even from a different folder. Two clones on the same Docker engine can also share [the same database and volumes](docs/maintenance.md#docker-transfer). If you find an existing portal, confirm which installation you mean to use before continuing.

1. Install Docker with Linux containers and Compose on [Windows](https://docs.docker.com/desktop/setup/install/windows-install/), [macOS](https://docs.docker.com/desktop/setup/install/mac-install/) or [Linux](https://docs.docker.com/engine/install/). Connect to the internet for the first build.
2. **Windows** — Double-click **Open Ticket Support System.bat**. It can start Docker Desktop from its standard location. **macOS or Linux** — Start Docker and run `sh ./launchers/start-portable.sh`.
3. Run `docker compose ps` in the project folder. Wait for both `app` and `db` to show **healthy**. On the host, open [the local portal](http://127.0.0.1:8080/) and select **Create first administrator**.
4. Paste the private code from `.portable/first-admin.txt` into **Setup code**. Enter a username, email and password. Confirm the password, select **Create administrator** and sign in.
5. Store a private copy of `.portable/backup-identity.txt` separately from your backups. This key opens encrypted backups. The setup code cannot restore them.

<details>
<summary>Docker startup checks and missing setup link</summary>

On Windows, try `launchers\start-portable.bat` with Docker running. Check `docker info` and `docker compose version`. If another application uses port 8080, see [other ports](docs/maintenance.md#network-access).

The setup link appears only before the first account exists, on [127.0.0.1](http://127.0.0.1:8080/), [localhost](http://localhost:8080/) or HTTPS. If you only see **Sign in**, check which installation you opened. On a confirmed empty database, you can also run `docker compose exec app python manage.py createsuperuser`.

</details>

### Install without Docker

Follow the [native installation guide](docs/native-install.md) to prepare Python 3.12, PostgreSQL and its client tools, `age` and `age-keygen`. Create a dedicated database and login. Complete the [Windows](docs/native-install.md#windows) or [macOS and Linux](docs/native-install.md#macos-and-linux) steps to configure the environment, generate backup keys, apply migrations and create the first administrator.

### Install with Windows Setup

1. On [GitHub Releases](https://github.com/blaster3618/ticket-managing-system/releases), choose the published **v1.0.0** release. If it is missing, wait for publication. GitHub Actions artifacts are test builds.
2. Download `TicketSupportSetup-1.0.0-x64.exe`, `SHA256SUMS.txt`, `release-manifest.json` and `release-manifest.sig`. [Verify the signed manifest and installer](docs/maintenance.md#verify-the-windows-release) before opening Setup. The EXE has no Windows publisher signature. Keep Windows security controls enabled.
3. Use Windows x64 build 17763 or later with the [Visual C++ x64 runtime](https://aka.ms/vc14/vc_redist.x64.exe). Run the verified Setup file and approve the prompt. Keep that file for maintenance and removal.

| Choose | When to use it |
| --- | --- |
| **Install a portal** | Start with an empty database or reconnect data retained after uninstall. Verify the folder, counts and last backup before reconnecting. |
| **Migrate an existing portal (PostgreSQL 17)** | Copy a stopped, manually deployed portal. The original stays in place. The copy starts with mail and automatic startup paused. |
| **Modify installation** | Change startup and network access, upgrade, repair, or uninstall and keep all data. Upgrade an older preview before changing its settings. |

**New portal.** Choose **Install a portal → Install a new portal**. Keep **Start manually** and **This computer only** for the first check. Use port `8080` if available. Open **Ticket Support System** from the Start menu, select **Copy code and open setup**, then create the first administrator on the host. Sign in, [save a backup and the recovery key separately](#database-and-backups) and [test a case](#check-your-first-case) with fictional data.

**Existing portal.** Verify the selected installation and data path. If you expect existing cases and Setup offers an empty portal, stop. [Verify a backup and stop the portal and workers](docs/maintenance.md#installer-managed-windows-portal) before maintenance. Use **Upgrade** for a supported older version and **Repair** for an earlier v1.0.0 build. A portal already on v1.0.0 will show the same version as current.

#### Choose when Windows starts the portal

On a new installation select **Startup**. To change it later, reopen Setup and choose **Modify installation → Change startup and network access**. Choose the standard or imported portal. Network access is a separate choice.

| Startup choice | What happens after a restart |
| --- | --- |
| **Start manually** | Open the Start menu shortcut when needed. |
| **Start automatically after Windows sign-in** | The installing user's Startup shortcut launches the portal in the background when that account signs in. |
| **Start automatically when Windows boots, before sign-in** | Task Scheduler starts the local database, portal and workers under the same account with limited privileges. No desktop session or automatic Windows login is required. |

For boot startup, launch and approve Setup with the same Windows account. The [boot trigger](https://learn.microsoft.com/en-us/windows/win32/taskschd/boottrigger) uses [S4U](https://learn.microsoft.com/en-us/windows/win32/taskschd/principal-logontype) without storing a password. Keep data on local storage. EFS-encrypted files and authenticated network shares are unavailable to this task. Check that local policy permits batch logon. If the host sleeps or powers down, clients lose access.

Setup also uses Windows Basic User mode so that the portal starts without administrator rights even if the scheduled account belongs to Administrators. After sign-in, the Start menu shortcut checks the running portal and opens it. The task may show **Ready** after starting the background process. Check the login page to confirm startup.

If an earlier v1.0.0 draft already used boot startup, repair it first. Then choose **Modify installation → Change startup and network access**, select **Start automatically when Windows boots, before sign-in** and apply it again to update the existing task.

## Check your first case

Use fictional data on [the local portal](http://127.0.0.1:8080/) or your configured port. Leave automatic email off. Use a separate browser profile per role or sign out between steps.

> **Using Windows preview Build 31?** Its Settings page still lists accounts, the default logo and backups under **Administration**, case options under **System configuration** and email under **Communications**. The paths below follow the current source. See the [settings guide](docs/administrator.md#find-a-setting) for the new sections and role permissions.

1. **[Administrator](docs/administrator.md).** Check **Settings → Cases → Categories** and **Functional modules** for active choices. Open **Settings → People & access → Accounts, roles and groups**. Under **Accounts → Groups**, add *Northstar*. Saving creates a parent company.
2. **Administrator.** Under **Accounts → Users**, add a **Staff** account and two **Customer** accounts in *Northstar*. Expand **Account role** to choose each role. Give each a username, first name and distinct test email. Save each temporary password privately when it appears. Create a second group with one more customer for the privacy check.
3. **[Customer](docs/customer.md#submit-a-case).** Sign in and change the temporary password. Choose **New case**, select the company, category, module and priority, then describe a problem such as *Invoice preview omits the address*. Attach a harmless test file, choose **Submit case** and save the reference and links to the case and file.
4. **[Staff](docs/support.md#reply-or-add-a-private-note).** Change the temporary password, find the reference in **Unassigned** and choose **Claim case**. Add an **Internal note**. Under **Public reply**, describe a fix, choose **Propose a solution** and send the reply.
5. **Original customer.** Check that the reply and attachment are visible and the internal note is hidden. Choose **Confirm resolution** and verify the status changes to **Closed**. See the [case lifecycle](docs/case-lifecycle.md) for other outcomes.
6. **Other customers.** Sign in separately and change each temporary password. The second *Northstar* customer should see a summary in **Organisation cases**. The customer in the other group should see no summary. Try the saved links as each customer. Neither should be able to open the case details or download the attachment.
7. **Administrator.** [Download a backup](#back-up-and-download) and [restart the portal](#start-or-stop-an-existing-installation). Confirm the original customer can still open the closed case and file.

## Choose access later

- **One computer.** Keep the local address. `127.0.0.1` always points to the device you are using.
- **Windows Setup on a trusted LAN.** Follow the [fixed IP steps](#use-a-fixed-ip-on-a-trusted-lan) below. Public access is optional.
- **Trusted network.** Start Docker or native mode with the [LAN option for your platform](docs/maintenance.md#network-access). Restrict the port to that network and try the printed host address from a second device.
- **Internet.** Set up a production host below. Never forward the local HTTP or PostgreSQL port to the internet. Changing the portal address in email settings only changes links in messages.

### Use a fixed IP on a trusted LAN

Windows Setup uses HTTP. Use an isolated test network and fictional credentials. For sensitive data, use an HTTPS deployment even on the LAN. Setup leaves the PC's IP, firewall and router unchanged.

1. **Choose a stable address.** On the host, run `ipconfig /all`. Find the connected Ethernet or Wi-Fi adapter, its IPv4 address, physical address and default gateway. In the router or DHCP server, [reserve the address](https://learn.microsoft.com/en-us/powershell/module/dhcpserver/add-dhcpserverv4reservation) for that adapter. For example, reserve `192.168.1.50` on `192.168.1.0/24`. Use values from your network. If using a manual IP instead, have the network administrator assign an unused address outside the DHCP pool with the correct prefix, gateway and DNS. Reconnect and verify with `ipconfig`.
2. **Enable LAN in Setup.** Choose **Modify installation → Change startup and network access**, stop the selected portal, choose startup, then select **This computer and a trusted local network (LAN)**. Enter the host's reserved IPv4 address. The adapter must use a Private or Domain profile. Setup accepts private addresses in `10.0.0.0/8`, `172.16.0.0/12` or `192.168.0.0/16`. Keep the local address for administration.
3. **Limit inbound traffic.** With administrator approval, open [Windows Firewall with Advanced Security](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/configure) using `wf.msc`. Under **Inbound Rules → New Rule → Custom**, select the installed `Runtime\Python\python.exe`, TCP and the portal's local port (default `8080`). Scope the local IP to the reserved address and remote IPs to the trusted subnet. Allow the connection only on the matching Private or Domain profile. Give the rule a recognizable name. Leave Public unchecked. Keep PostgreSQL private and leave router port forwarding off.
4. **Test from two devices.** On the host, open `http://127.0.0.1:8080/`. From a second device on the trusted subnet, open `http://192.168.1.50:8080/` with your address and port. Check the sign-in page. If you selected boot startup, restart the host and repeat the second-device test **before anyone signs in**. Ethernet or Wi-Fi must be connected at boot.

If the saved address is unavailable or the profile is untrusted, the launcher waits up to a minute and falls back to local access. Check the newest launcher log under `ProgramData\Ticket Support System\Logs`, correct the network and restart the portal. To turn off LAN, choose **This computer only** in Setup and remove the firewall rule you created.

### Open the portal over HTTPS

**Optional for public access.** You can stop after the LAN test. To offer internet access, deploy the production configuration on a separate host. Point a DNS name such as `support.example.com` at the public proxy, install a trusted certificate with renewal, and allow HTTPS on TCP 443. Keep the application listener on loopback and PostgreSQL private. Never forward the Windows Setup HTTP port to the internet.

Publishing code on GitHub does not deploy a portal. The host operator needs a dedicated DNS name, a trusted certificate and a private database. Customers still need accounts to sign in. Review the [production checklist](docs/production.md) and [Django deployment checks](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/) before switching traffic.

| Host | Follow the setup guide | Verify the running service |
| --- | --- | --- |
| [Windows Server with IIS](docs/windows-production.md#before-you-start) | Create a dedicated HTTPS site and a [boot task](docs/windows-production.md#5-install-automatic-startup). For an existing proxy, see [YARP](docs/windows-production.md#existing-yarp-installations). | [Run `check-production.ps1`](docs/windows-production.md#check-the-running-portal) |
| [Linux with systemd and Caddy](docs/linux-production.md#prepare-a-new-host) | Prepare the service account and [install the service](docs/linux-production.md#install-the-service). Configure Caddy for the public hostname. | [Run `portal check`](docs/linux-production.md#configure-caddy-and-check-https) |

1. **Prepare privately.** Follow the platform guide in order. Set `DJANGO_ALLOWED_HOSTS` to the hostname and `PORTAL_BASE_URL` to its HTTPS address in the external configuration. Keep `PORTAL_MAIL_PAUSED=1`. Only the web proxy should accept public traffic.
2. **Choose the database path.** Initialise only an empty database. To keep existing cases, [rehearse recovery](docs/production.md#rebuild-and-release-checks) in isolation with the original secret, database, uploads and mail settings. Follow the existing database steps for [Windows](docs/windows-production.md#existing-compatible-database) or [Linux](docs/linux-production.md#existing-portal).
3. **Verify before inviting users.** Check the certificate, login page, styles, database and worker. From a second device, open the HTTPS address and repeat the role and attachment checks. Confirm the service starts after a reboot without anyone signing in.
4. **Switch once.** For a move, [stop the old writers and transfer a final verified backup](docs/maintenance.md#rehearse-and-switch). Recheck counts, a recent case and an attachment. In **Settings → Workspace → Email**, confirm the portal address, sender and queued recipients before resuming delivery on one host.

**If a check fails**, keep mail paused and preserve both copies. Follow the [recovery steps](docs/maintenance.md#if-a-move-or-upgrade-fails). Roll back to a previous release only with a compatible database on [Windows](docs/windows-production.md#update-and-rollback) or [Linux](docs/linux-production.md#rollback-and-failed-switches).

## Start or stop an existing installation

On Windows, **Open Ticket Support System.bat** reopens a running local portal. When both native and Docker are configured and stopped, choose **1** for Native or **2** for Docker. They have separate databases. To choose again, stop the portal and remove only the preference file. Its location is `.local/open-mode.txt` or `Configuration/open-mode.txt` under [separate Windows data](docs/maintenance.md#separate-windows-data).

| Installation | Start on the host | Stop |
| --- | --- | --- |
| Docker on Windows | Double-click **Open Ticket Support System.bat** | `docker compose down` |
| Docker on macOS or Linux | `sh ./launchers/start-portable.sh` | `docker compose down` |
| Native Windows | Double-click **Open Ticket Support System.bat** for this computer or `launchers\start-local.bat` for trusted LAN access | Ctrl+C in the launcher |
| Native Windows with [automatic startup](docs/native-install.md#optional-windows-startup) | Sign in to the configured account and wait 30 seconds | [End the scheduled task](docs/maintenance.md#windows-sign-in-task) |
| Native macOS or Linux | `sh ./launchers/start-local.sh` for this computer or [enable LAN access](docs/maintenance.md#network-access) | Ctrl+C in the launcher |
| Windows Setup | Start menu, after sign-in or [before sign-in](#choose-when-windows-starts-the-portal) | [Stop for maintenance](docs/windows-preview.md#stop-for-maintenance) |
| [Windows production](docs/windows-production.md#daily-operation) | At boot before sign-in, or use `start-production.ps1` with the host configuration | `stop-production.ps1` with the same configuration. The stop persists across reboots. |
| [Linux production](docs/linux-production.md#operation-and-recovery) | At boot or `sudo systemctl start ticket-portal` | `sudo systemctl stop ticket-portal` |

Closing the browser leaves the portal running. Run local commands in the project folder. **Never add `-v` or `--volumes` to a routine Docker stop.** It deletes stored data. The email worker, deadline checks and automatic backups need the portal running.

## Database and backups

Sign in as a **superuser**. Open **Settings → System → Database and backups** or use the [local database page](http://127.0.0.1:8080/settings/database/) on the default port.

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
