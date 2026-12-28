# Shared deployment layout

[Production checklist](production.md) · [Windows](windows-production.md) · [Linux](linux-production.md)

Use this optional administration directory on an **existing managed installation** with two verified releases. It provides the same names and commands on both platforms. The boot task, web proxy, worker and recovery controls continue to use their original paths. New installations should first follow the platform guide.

| Relative path | Windows target | Hosted Linux target |
| --- | --- | --- |
| `releases/current`, `releases/previous` | Approved full-commit folders | Launcher-selected release and designated rollback release |
| `runtime/current`, `runtime/previous` | Each release's own `.venv` | Shared `venv-*` when both requirements files match |
| `config` | `config` | `config` on grouped hosts, `state/config` on legacy hosts |
| `data`, `logs` | `data` and `data/logs` | `state` and `state/logs` on grouped hosts, both map to `state` on legacy hosts |
| `static` | `proxy/staticfiles` or `data/staticfiles` | `public-static/<active-id>` |
| `backups` | `data/backups` | `backups` |

**These are live directory links.** Treat them as read-only. Never publish the administration directory, put it in a checkout, run recursive cleanup through it or follow its links in backups. Keep secrets and actual host records private. The installed `portal.py` and `layout.json` contain the tool and a local index of paths, commits and the tool digest. Never put credentials in this directory.

## Before installation

Use a trusted Python 3.12+ interpreter outside the managed releases, a reviewed copy of [the installer](../deploy/layout/portal_layout.py) and canonical absolute paths. Keep the administration directory outside the installation tree, under a parent controlled by the operator. Restrict it at creation. Test access using the actual service identity. If a sandbox maps users to the same identity, its file permissions cannot separate them. Keep independent approval records elsewhere.

Check the active release through the existing host controls and confirm the rollback release is compatible. Run the offline tests from the reviewed repository, then rehearse on a staging host.

```sh
python -B -m unittest scripts.tests.test_portal_layout scripts.tests.test_approved_release scripts.tests.test_retire_legacy
python -B -m unittest scripts.tests.test_hosted_linux scripts.tests.test_sync_windows
```

### Hosted Linux

This profile reads the release references in `portal.env`, `manage-release.sh`, `run-web.sh`, `run-mail.sh`, `start-mail.py` and the static path in `deployment_settings.py`. The two run scripts must select one shared interpreter. Check installed packages separately. Each `releases/<id>` needs a trusted `backups/pre-<id>/release.json` with a full lowercase `commit` and a `files` map from relative paths to SHA-256 hashes. Keep both receipts even when rotating older backups.

Set `ROOT` to the existing private host directory and `PREVIOUS` to the full rollback commit. Run from the reviewed repository as the deployment owner.

```sh
set -eu
umask 077
admin=/opt/ticket-portal-admin
mkdir -m 700 "$admin"
python3.12 -I -B -S deploy/layout/portal_layout.py install --profile linux \
  --root "${ROOT:?}" --previous "${PREVIOUS:?}" --home "$admin"
python3.12 -I -B -S "$admin/portal.py" check
python3.12 -I -B -S "$admin/portal.py" path current
```

### Windows

Use an elevated Windows PowerShell 5.1 session with permission to create directory symlinks. The installer relies on the operator to enforce the Windows ACL. Set `$root` and `$python` to the existing private host directory and trusted interpreter. The host's `config\deployment.json` must contain absolute `Active`, `Previous` and `State` paths. Each `releases\<full-commit>` needs an `ops\release-<full-commit>.json` receipt under the host root with `commit` and a `sha256` file map. Use forward slashes in relative inventory keys. The source inventory excludes the release's virtual environment.

```powershell
$ErrorActionPreference = 'Stop'
$admin = 'C:\TicketPortal-Admin'
if (Test-Path -LiteralPath $admin) { throw 'Review the existing directory first' }
$acl = New-Object System.Security.AccessControl.DirectorySecurity
$acl.SetSecurityDescriptorSddlForm('D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)')
[IO.Directory]::CreateDirectory($admin, $acl) | Out-Null
Get-Acl -LiteralPath $admin | Format-List Owner, AccessToString
& $python -I -B -S .\deploy\layout\portal_layout.py install --profile windows --root $root --home $admin
if ($LASTEXITCODE) { throw 'Installation failed' }
& $python -I -B -S "$admin\portal.py" check
if ($LASTEXITCODE) { throw 'Layout check failed' }
```

For Windows scripts that previously pinned an old interpreter, [approved_release.py](../deploy/layout/approved_release.py) supports hosts with an independent `ops\ReleaseControls-v1\guard.py current` command that emits the approved deployment JSON. Use a protected copy outside the releases. Pin the hashes of the bootstrap interpreter, resolver and guard from reviewed sources. Invoke the resolver with `--root` and `--guard-sha256`, require exit code zero and a single result before selecting its `.venv\Scripts\python.exe`. Test the read-only database check before retiring any release. Keep the previous private script and approvals for recovery.

### Group existing hosted Linux launchers

The [preparation tool](../deploy/layout/prepare_hosted.py) supports the original hosted launcher format. It writes a private candidate tree without changing the running installation. Use the trusted bootstrap Python and a new staging name. Set `PROXY_MODULE` to the existing local HTTPS adapter filename. Keep this output off Git and outside the public directory.

```sh
umask 077
python3.12 -I -B -S deploy/layout/prepare_hosted.py \
  --root "$ROOT" --admin "$admin" --stage "$ROOT/staging/grouped" \
  --proxy-module "${PROXY_MODULE:?}"
```

Review the output with the operator. Check for any custom paths. The tool stops when required patterns are missing. Preserve the original scripts and settings before cutting over.

| Physical path | Purpose |
| --- | --- |
| `config/` | Private `portal.env`, `db.env`, `route.env` |
| `ops/` | Startup scripts, web server, mail supervisor, deployment settings, HTTPS adapter and host tools |
| `state/config/` | Existing writable mail settings, separate from the private environment |
| `state/logs/` | Web, worker and supervisor logs, including rotated generations |
| `state/` | Existing attachments, process identities and lock files |
| `start-services.sh`, `manage-release.sh` | Compatibility entry points for existing boot and management commands |

1. Rehearse in isolation with both approved releases. Validate the administrative tool in a **separate, empty private directory outside the installation**. Use the reviewed tool version from the same preparation run. Its digest is pinned by the new mail launcher.
2. Adapt the private switch controller to use the new environment and operations paths, including the web process identity and `PYTHONPATH`. Keep release receipts, rollback data and non-public files in their original locations. Keep application and database backups together.
3. Under the host's existing maintenance lock, wait for idle, pause just the portal and worker and verify a fresh backup. Place the prepared directories and entry points, preserve file modes and move existing logs to `state/logs`. Refresh and verify the new administration directory before making it active at its configured path.
4. Run the host's migration check and start web then mail. After successful normal startup, `ops/start-mail.py` runs the pinned `portal.py refresh` and propagates failures. Use the same startup sequence after every update, rollback and recovery. A status probe or background retry never changes links. Check both slots, public login, CSS, attachments and a fresh inbox heartbeat before accepting the switch.
5. If a check fails, stop the affected portal processes, restore the saved launchers, log paths and administration directory and verify the former release. Keep historical scripts with their original path layout. For a later tool upgrade, update the launcher's digest from the reviewed new installer.

### Automatic refresh on managed Windows hosts

The optional [scheduled task](../deploy/layout/install-refresh.ps1) runs the [synchronizer](../deploy/layout/sync_windows.py) every minute. Use it only on managed hosts that already have all of the following.

- A private `ops\ReleaseControls-v1\guard.py` that validates both releases when called with `saved <path-to-deployment.json>`.
- Existing `ops\control.lock` and `config\update.lock` files used by the deployment controller.
- Windows symbolic link privileges and an administrator-controlled `tools\python312\python.exe`.

Existing private switching, boot, proxy and recovery scripts keep their original locations. The installed Windows administration tool may stay on its original reviewed version. Other hosts can [refresh manually](#use-and-refresh).

From elevated Windows PowerShell, copy those two files into the protected `ops\StandardLayout-v1` directory. Check both file hashes independently. Permit only SYSTEM and Administrators. Supply the four trusted SHA-256 digests from the approved host and reviewed package. Use the same values for later checks or removal.

```powershell
$installer = "$root\ops\StandardLayout-v1\install-refresh.ps1"
$options = @{
    Root = $root
    Admin = $admin
    TaskName = 'TicketPortalAdminRefresh'
    PythonSha256 = $pythonHash
    GuardSha256 = $guardHash
    PortalSha256 = $portalHash
    SyncSha256 = $syncHash
}
& $installer -Action Sync @options
& $installer -Action Install @options
& $installer -Action Check @options
```

The task runs as SYSTEM with a three-minute limit and ignores overlapping starts. On a change, it takes the control and update locks in order, validates both releases with the host guard, runs `refresh` and checks the links. It defers while stopped, locked or pending, then retries on the next tick. A changed tool or invalid approval needs operator review. Check the task result and the actual current and previous links after deployment. A zero task result can include a deferred run.

To disable the automation, run `& $installer -Action Remove @options`. Wait for any active run to finish before retiring the two private helper files. Manual `portal.py refresh` and `check` remain available. This task never initiates deployment.

## Use and refresh

Run the installed `portal.py` with the trusted interpreter and `-I -B -S`. Coordinate all changes with the host operator and serialize them with release maintenance.

- `check` validates both source inventories and the directory links against the host's records. Local inventories depend on trustworthy records. Continue to use independent release approval, runtime checks and backups.
- `path current` prints the verified physical directory. Other keys are `previous`, `current-runtime`, `previous-runtime`, `config`, `data`, `logs`, `static`, `backups`, `attachments` and `settings`. The last key finds the actual environment file, including Linux `portal.env`.
- After a successful **update or rollback**, confirm the automatic refresh with `check`. Allow one scheduler interval after Windows maintenance finishes. On a manual installation run `refresh` and then `check`. Until refresh, links can still point to the former release and the commands that check them will fail. On Linux the former current release becomes the default rollback slot after a switch. Supply `refresh --previous <full-commit>` to designate a different verified rollback. Follow the host's own switch procedure, including independent health checks.
- Verify HTTPS login, CSS, database, worker heartbeat and queue. On shared servers also compare the original services and remote access checks. No part of the layout installation requires an IIS reset, service restart, database migration or change to firewall rules.
- `remove` validates the installed entries, removes the links, tool and index and leaves the empty administration folder. It never recursively deletes targets. For a tool upgrade, use the existing tool to remove its entries first, then run the reviewed installer in the same private empty directory. Stop and inspect foreign entries or unexpected links manually.

## Retire a historical Windows release

Keep current and previous available. Only move older versions after checking services, processes, scheduled tasks, private scripts, pending changes and recovery procedures for dependencies. Preserve the original release receipts and a recovery copy of any changed helper. Keep historical controls intact and restore their releases before using those controls.

Use [retire_legacy.py](../deploy/layout/retire_legacy.py) with the host maintenance locks held and an empty, administrator-only vault outside the installation on the same volume. Set `$vault` and `$retired` to the approved vault and full lowercase commit. Repeat `--commit` for each additional release. Use the identical arguments for every action.

```powershell
$selection = @('--root', $root, '--vault', $vault, '--commit', $retired)
& $python -I -B -S .\deploy\layout\retire_legacy.py plan @selection
if ($LASTEXITCODE) { throw 'Review classification and inventories' }
```

Review the plan. Replace `plan` with `archive` to move the selected directories intact, then run `verify` and confirm each listed location. To reverse the move, use `restore` followed by `verify`. Check the exit code each time. After an interruption, review both locations and the manifest before repeating the intended operation. Never overwrite a collision.

The vault keeps `retirement.json`, source files and the original virtual environments. Verification checks source hashes, receipt hashes and environment metadata including file sizes and modification times. Independently validate the runtime before executing a restored copy. Moving these folders saves no disk space and supplies no off-host backup. Retention is an explicit operator decision after every release.
