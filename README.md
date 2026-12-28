# Ticket Support System

[Install](#set-up-a-new-portal) · [Start or stop](#start-or-stop-an-existing-installation) · [Guides](#choose-a-guide) · [Repository map](#where-to-find-things)

Customers can report an issue, follow the conversation and confirm a solution. Support teams can assign cases, keep private notes and track unanswered requests.

**Already have a portal address?** Open it in your browser. Sign in with the username and temporary password from your administrator, then set a new password when prompted. Only the host computer needs to run the software.

## Choose a guide

| Guide | What it covers |
| --- | --- |
| [Customer](docs/customer.md) | Submit a case, attach files and respond to a solution |
| [Support](docs/support.md) | Claim cases, reply, hand over work and export conversations |
| [Administrator](docs/administrator.md) | Manage groups, companies, users, email and closure policies |
| [Developer](docs/developer.md) | Find the code, run tests and check migrations |
| [Maintenance and handover](docs/maintenance.md) | Start an existing installation, back up data, update and recover |
| [Windows production](docs/windows-production.md) | Configure IIS and HTTPS or [update an existing YARP installation](docs/windows-production.md#existing-yarp-installations) |
| [Linux production](docs/linux-production.md) | Run with systemd, Caddy and PostgreSQL, check health and switch releases |
| [Production infrastructure](docs/production.md) | Plan a rebuild, keep host information private and check shared services |
| [Deployment layout](docs/deployment-layout.md) | Find and check the active release, rollback copy, configuration and data on managed Windows and Linux hosts |
| [Case lifecycle](docs/case-lifecycle.md) | Understand statuses, deadlines and who can view a case |
| [Reporting data dictionary](docs/data-dictionary.md) | Interpret CSV columns, joins, metrics and audit records |

## Set up a new portal

Choose **one** installation method on a host that can stay on while the portal is in use. Each mode runs the website, email and deadline processing, and encrypted weekly backups.

| Mode | Host | Best for |
| --- | --- | --- |
| [Native](#install-without-docker) | Windows, macOS or Linux | Local use and trusted LANs |
| [Docker](#install-with-docker) | Windows, macOS or Linux with Linux containers | A portable installation on a trusted network |
| [Windows production](docs/windows-production.md) | Windows Server with IIS and PostgreSQL | A dedicated HTTPS address and automatic startup before sign-in |
| [Linux production](docs/linux-production.md) | Linux with systemd, Caddy and PostgreSQL | A dedicated HTTPS address and automatic startup at boot |

The default native and Docker launchers serve HTTP. Keep them on a trusted network. For public access, start with the [production checklist](docs/production.md) and your platform's guide. Store private host settings outside the checkout.

**Already have cases?** Read the [handover checklist](docs/maintenance.md#handover) and [update procedure](docs/maintenance.md#updates) first. Native and Docker installations have separate storage. Copying the source folder alone leaves your database and uploads behind.

### Install without Docker

Follow the [native installation guide](docs/native-install.md) for Python, PostgreSQL and backup encryption. Complete the shared preparation, then use the instructions for [Windows](docs/native-install.md#windows) or [macOS and Linux](docs/native-install.md#macos-and-linux). Continue to [check your first case](#check-your-first-case) once the portal is running.

**Windows startup is optional.** Native installations start manually by default. On the host PC, you can [enable automatic startup after sign-in](docs/native-install.md#optional-windows-startup) for this computer only or for a trusted LAN.

### Install with Docker

1. Install Docker with Linux containers and Compose for [Windows](https://docs.docker.com/desktop/setup/install/windows-install/), [macOS](https://docs.docker.com/desktop/setup/install/mac-install/) or [Linux](https://docs.docker.com/engine/install/). Start Docker and wait for its engine. The first setup needs internet access.
2. [Download the project](https://github.com/blaster3618/ticket-managing-system) using **Code → Download ZIP** and extract it, or clone it. Open a terminal in the folder containing `compose.yaml`.
3. Run `docker info` and `docker compose version`. Check that the server responds and Compose prints a version.
4. Double-click `launchers\start-portable.bat` on Windows or run `sh ./launchers/start-portable.sh` on macOS or Linux. Use the launcher first so it can create the private configuration and backup keys before starting the containers.
5. Wait for the portal address. Run `docker compose ps` and confirm that `app` and `db` are healthy.

Create the first administrator **once on an empty database**.

```sh
docker compose exec app python manage.py createsuperuser
```

## Check your first case

1. On the host, open [the portal](http://127.0.0.1:8080/). Sign in and set a new password when prompted. Open [Administration](http://127.0.0.1:8080/admin/) and follow the [administrator guide](docs/administrator.md) to create a group, configure email and add staff and customer accounts.
2. For another device, enable LAN access and open the host address printed by the launcher. `127.0.0.1` refers to the device you are using.
3. Submit a harmless case as a test customer. Have a staff member claim it and propose a solution. Confirm it as the customer and check **Closed**. Use test mailboxes if email is enabled.

## Start or stop an existing installation

Run commands from the project folder. The [launchers](launchers/) folder contains `start-local` for native installations and `start-portable` for Docker. Keep using the method that owns your data.

| Installation | Start | Stop |
| --- | --- | --- |
| Native Windows | `.\launchers\start-local.ps1` in PowerShell for host-only access. Double-click `launchers\start-local.bat` for LAN access. | Ctrl+C |
| Native Windows with [automatic startup](docs/native-install.md#optional-windows-startup) | Sign in to the configured Windows account. Startup begins after 30 seconds. | [End the scheduled task](docs/maintenance.md#windows-sign-in-task) |
| [Windows production](docs/windows-production.md#daily-operation) | At system boot or with `start-production.ps1` | `stop-production.ps1` |
| [Linux production](docs/linux-production.md#operation-and-recovery) | At boot or with `sudo systemctl start ticket-portal` | `sudo systemctl stop ticket-portal` |
| Native macOS or Linux | `sh ./launchers/start-local.sh` for host-only access. See [network access](docs/maintenance.md#network-access) for LAN use. | Ctrl+C |
| Docker on Windows | Double-click `launchers\start-portable.bat` | `docker compose down` |
| Docker on macOS or Linux | `sh ./launchers/start-portable.sh` | `docker compose down` |

Never add `--volumes` to a routine Docker stop. It deletes stored data. Preserve the private folders and keep the recovery key separate from the [backups](docs/maintenance.md#backups).

## Where to find things

| Location | Purpose |
| --- | --- |
| [docs/](docs/) | User guides, installation, maintenance and recovery |
| [launchers/](launchers/) | Windows, macOS and Linux startup scripts for native and Docker installations |
| [deploy/](deploy/) | [Docker entry points](deploy/docker/), [Windows](deploy/windows/) and [Linux](deploy/linux/) production tools, and [release management](deploy/layout/) |
| [scripts/](scripts/) | Runtime supervision, scheduled backups, restore tools and [operational tests](scripts/tests/) |
| [accounts/](accounts/), [tickets/](tickets/), [mail_integration/](mail_integration/) | Account access, case handling and email, each with its own tests |
| [config/](config/), [manage.py](manage.py) | Django settings, routes and management commands |
| [templates/](templates/), [static/](static/) | Portal and email layouts, styles, browser scripts and images |
| `.local/`, `.portable/`, `.venv/`, `private-attachments/` | Private installation files created on the host. Keep them out of Git and preserve them during upgrades. |

If something fails, start with [troubleshooting](docs/maintenance.md#troubleshooting). For offline use, open this README and the linked `.md` files in a Markdown viewer or text editor.
