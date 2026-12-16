# Ticket Support System

Use the portal to report a problem, follow the conversation with support and confirm a solution. Support teams can assign cases, keep private notes and track unanswered requests.

## Have a portal address already?

Open the address your administrator gave you in a browser. Sign in with your username and temporary password, then choose a new password when prompted. You can use a computer, tablet or phone. Only the computer hosting the portal needs to run the software.

| I want to… | Start here |
| --- | --- |
| Submit a case, attach a file or respond to a solution | [Customer guide](docs/customer.md) |
| Manage a queue, reply, hand over a case or export a conversation | [Support guide](docs/support.md) |
| Set up groups, users, email, policies and backups | [Administrator guide](docs/administrator.md) |
| Run tests, check migrations or release an update | [Developer guide](docs/developer.md) |

## Set up a new portal

Choose a host that can stay on while people use the portal. Both installation options run the web application, email and deadline worker, and weekly encrypted backups. They use HTTP for a trusted network. Arrange HTTPS before allowing public access.

| Installation | Best for | First setup |
| --- | --- | --- |
| **Native** on Windows, macOS or Linux | You want to run directly on the host and manage Python, PostgreSQL and backup tools yourself. | [Install without Docker](docs/native-install.md) |
| **Docker** on Windows, macOS or Linux | You want the launcher to build the application and manage the database in containers. | [Install with Docker](#install-with-docker) |

**Moving or upgrading a portal with existing cases?** Start with [maintenance and recovery](docs/maintenance.html#updates). Copying the project folder alone leaves the database and attachments behind. Two copies on the same Docker engine share the default project volumes.

## Install without Docker

Follow the [native installation guide](docs/native-install.md) to prepare a dedicated PostgreSQL database, install Python dependencies, generate the backup keys and create your first administrator. Choose [Windows](docs/native-install.md#windows) or [macOS and Linux](docs/native-install.md#macos-and-linux) after completing the shared preparation.

Once configured, use `.\start-local.ps1` in Windows PowerShell or `sh ./start-local.sh` on macOS and Linux. These commands start on the host only by default. The [native guide](docs/native-install.md#4-verify-stop-and-maintain) covers network access and restarts. Skip the Docker steps below.

## Install with Docker

### 1. Prepare the host

1. Install Docker with Linux containers and Docker Compose on [Windows](https://docs.docker.com/desktop/setup/install/windows-install/), [macOS](https://docs.docker.com/desktop/setup/install/mac-install/) or [Linux](https://docs.docker.com/engine/install/). Start Docker. The first setup needs internet access.
2. On [GitHub](https://github.com/blaster3618/ticket-managing-system), choose **Code → Download ZIP** and extract it, or clone the repository. Open a terminal in the folder containing `compose.yaml`.
3. Run both checks. Wait until the first shows a running server and the second prints a version.

```sh
docker info
docker compose version
```

### 2. Start the portal

Use the launcher first. It prepares the private configuration and backup keys, builds the application and starts the database and portal.

| Host | What to run from the project folder |
| --- | --- |
| Windows | Double-click `start-portable.bat` |
| macOS or Linux | Run `sh ./start-portable.sh` |

Wait for the launcher to print the portal address. Run `docker compose ps` to check that `app` and `db` are healthy.

### 3. Create the first administrator

Run this **once, on an empty installation**, and follow the prompts. Keep the credentials private.

```sh
docker compose exec app python manage.py createsuperuser
```

Open [Administration](http://127.0.0.1:8080/admin/) on the host and sign in. Set a new password when prompted, then return to Administration. Follow the [administrator checklist](docs/administrator.md) to create a group, configure email and add a staff member and customer.

### 4. Check access and send a first case

- **On the host**, open [the portal](http://127.0.0.1:8080/).
- **On another device**, join the same network and use the **Same-network devices** address printed by the launcher. `127.0.0.1` always points to the device you are using. If the host address changes, rerun the launcher and share the new address.
- Sign in as a test customer, select **New case** and submit a harmless example. Have the staff member claim it and propose a solution. Confirm it as the customer and check **Closed**. Use test mailboxes if email is enabled.

## Stop, restart and keep your data

**Docker.** Run `docker compose down` in the project folder to stop. Run the same launcher to restart. **Do not add `--volumes`**. It deletes stored data. Keep `.portable` private, store the matching `backup-identity.txt` separately and copy successful backups off the host.

**Native.** Press Ctrl+C in the launcher. Leave the PostgreSQL service available for the next start. Preserve `.local`, `private-attachments`, the database and a separate copy of the backup key. Existing Windows installations with bundled PostgreSQL can continue using `start-local.bat` for LAN access.

## If setup stops

| What you see | What to check |
| --- | --- |
| Native setup is missing | Complete the [native setup](docs/native-install.md) in the same folder as `manage.py`. The private settings and virtual environment are created on your host. |
| PostgreSQL is unavailable | Check the database service, host and port. Verify the connection using the [database check](docs/native-install.md#2-create-a-database-for-the-portal). |
| Docker cannot connect to the engine | Start Docker, select Linux containers on Windows and wait for `docker info` to show the server. Rerun the launcher. |
| The portal works only on the host | Check the printed network address, both devices' network and the host's private-network firewall rule for the portal port. |
| Setup reports a missing backup identity | Stop and locate the original private key. A newly generated key cannot decrypt previous backups. |
| The app does not become healthy | Run `docker compose ps` and `docker compose logs --tail 50 app`. Remove sensitive details before sharing logs. |

For offline handover, open [START-HERE.html](START-HERE.html) and [docs/maintenance.html](docs/maintenance.html) in a browser from the extracted folder. They cover startup problems, backup, restore and updates. See also the [case lifecycle](docs/case-lifecycle.md) and [reporting data dictionary](docs/data-dictionary.md).
