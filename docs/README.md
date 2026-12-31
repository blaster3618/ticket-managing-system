# Ticket Support System guides

[Project home](../README.md) · [Start or stop the portal](../README.md#start-or-stop-an-existing-installation) · [Troubleshooting](maintenance.md#troubleshooting)

If you have a portal address, open it in a browser and choose your role below. If you run the host, first [identify the installation](#identify-an-existing-installation) so you use the correct startup, update and recovery procedure.

[Use the portal](#use-the-portal) · [Install](#install-a-new-portal) · [Operate and recover](#operate-and-recover) · [Develop and report](#develop-and-report) · [Repository map](#repository-map)

## Use the portal

| Role | Start here | Common tasks |
| --- | --- | --- |
| Customer | [Customer guide](customer.md) | [Submit a case](customer.md#submit-a-case) · [Follow up and close](customer.md#follow-up-and-close) |
| Support staff | [Support guide](support.md) | [Reply or leave a private note](support.md#reply-or-add-a-private-note) · [Manage existing cases](support.md#manage-existing-work) |
| Administrator | [Administrator guide](administrator.md) | [Set up email](administrator.md#2-configure-email-before-inviting-users) · [Manage accounts](administrator.md#3-add-and-maintain-accounts) · [Set policies](administrator.md#4-set-operating-policies) |
| Anyone following a case | [Case lifecycle](case-lifecycle.md) | [Status and next action](case-lifecycle.md#status-and-next-action) · [Deadlines and closure](case-lifecycle.md#replies-deadlines-and-closure) |

## Install a new portal

You can finish setup and [test a case](../README.md#check-your-first-case) on one computer before choosing how other devices will connect.

| Intended use | Procedure |
| --- | --- |
| Run locally with Docker and Compose | [Docker quick start](../README.md#install-with-docker) |
| Manage Python and PostgreSQL yourself | [Native installation](native-install.md) for [Windows](native-install.md#windows) or [macOS and Linux](native-install.md#macos-and-linux) |
| Install the Windows release | [Windows Setup](../README.md#install-with-windows-setup) and [signature verification](maintenance.md#verify-the-windows-release) |
| Test a release or CI preview with fictional data | [Clean Windows PC checklist](windows-preview.md) and [results form](windows-preview.md#7-report-the-results) |
| Plan a public HTTPS service | [Production planning](production.md), then [Windows Server and IIS](windows-production.md) or [Linux, systemd and Caddy](linux-production.md) |

## Identify an existing installation

Check the launcher, service or task that actually starts the portal. One computer can hold several installations with different databases. Confirm the active host, port, database and data location before making changes.

| What starts the portal | Where to look | Operating instructions |
| --- | --- | --- |
| Docker Compose | `compose.yaml`, the Compose project and its volumes, and settings under `.portable` or `PORTAL_PORTABLE_DIR` | [Docker updates](maintenance.md#docker-installations) · [Transfer](maintenance.md#docker-transfer) |
| Native launcher in a source folder | `manage.py`, `launchers/`, the private environment under `.local` or the Windows data pointer | [Native updates](maintenance.md#native-installations) · [Separate Windows data](maintenance.md#separate-windows-data) |
| Installed Windows shortcut | `Application`, `Launchers` and `Runtime` under the installation folder, with a separate data folder under `ProgramData` | [Installer maintenance](maintenance.md#installer-managed-windows-portal) |
| Windows production task or Linux systemd service | Service configuration, release path and private state directory | [Windows operations](windows-production.md#daily-operation) · [Linux operations](linux-production.md#operation-and-recovery) |

For a host that already uses a shared administration directory, see the [managed directory layout](deployment-layout.md). Its links point to the installations they manage.

## Operate and recover

| Situation | Next step |
| --- | --- |
| Taking over a host | [Handover record](maintenance.md#handover) · [Routine checks](maintenance.md#routine-checks) |
| Cannot open the portal | [Startup and shutdown](../README.md#start-or-stop-an-existing-installation) · [LAN access](maintenance.md#network-access) · [Logs](maintenance.md#logs-and-diagnostics) |
| Cannot sign in or receive email | [Account recovery](maintenance.md#account-access) · [Delivery and retries](maintenance.md#delivery-timing-and-retries) |
| Need a recoverable copy | [Back up and locate the key](maintenance.md#check-and-save-through-the-portal) · [Command-line backup](maintenance.md#take-a-manual-backup) |
| Need to recover records or move computers | [Choose a recovery method](maintenance.md#backups) · [Rehearse the switch](maintenance.md#rehearse-and-switch) |
| Updating software | [Updates by installation type](maintenance.md#updates) · [Failed move or upgrade](maintenance.md#if-a-move-or-upgrade-fails) |

## Develop and report

- The [developer guide](developer.md) covers isolated checks, PostgreSQL integration, [migration rehearsal](developer.md#upgrade-an-existing-database) and [building the Windows preview](developer.md#windows-installer-preview).
- The [reporting data dictionary](data-dictionary.md) explains export scope, relationships, [field definitions](data-dictionary.md#field-definitions), metrics and [PostgreSQL queries](data-dictionary.md#example-postgresql-queries). Exports cover selected records. Use encrypted backups for recovery.

## Repository map

| Purpose | Location |
| --- | --- |
| Open the portal | [Open Ticket Support System.bat](../Open%20Ticket%20Support%20System.bat) in the project root · [launchers/](../launchers/) for native and Docker scripts |
| Install or manage a release | [compose.yaml](../compose.yaml) · [Docker](../deploy/docker/) · [Windows](../deploy/windows/) · [Linux](../deploy/linux/) · [Managed layouts](../deploy/layout/) |
| Run workers, backups and recovery | [scripts/](../scripts/) · [Operational tests](../scripts/tests/) |
| Change application features | [accounts/](../accounts/) · [tickets/](../tickets/) · [mail_integration/](../mail_integration/) |
| Find Django settings, routes and commands | [config/](../config/) · [manage.py](../manage.py) |
| Edit pages, emails and browser assets | [templates/](../templates/) · [static/](../static/) |

**Private host files stay out of Git.** Preserve `.local/`, `.portable/`, `private-attachments/`, private environment files and [Windows data pointers](maintenance.md#separate-windows-data) where present. Account for external databases, volumes and production configuration as well. Store backups and their matching recovery keys separately.
