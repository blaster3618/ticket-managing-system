# Shared deployment layout

[Project home](../README.md) · [All guides](README.md) · [Production handover](production.md)

For a fresh hosted Linux installation with one release and `config/release.json`, see [cleanup without an administration directory](#hosted-linux-with-one-release).

Use this optional administration directory on an **existing managed installation with two verified releases**. It gives Windows and hosted Linux operators the same directory names and commands. The boot task, web proxy, worker and recovery controls keep their original paths.

For a new portal, start with [Windows Server and IIS](windows-production.md) or [Linux and Caddy](linux-production.md). Return here only when you have the host controls and inventories described below.

| Task | Procedure |
| --- | --- |
| Add a private administration directory | [Check prerequisites](#before-installation), then install on [hosted Linux](#hosted-linux) or [Windows](#windows) |
| Maintain an existing layout | [Verify, refresh or remove links](#use-and-refresh) |
| Adapt an existing deployment | [Group Linux launchers](#group-existing-hosted-linux-launchers) or [schedule Windows refresh](#automatic-refresh-on-managed-windows-hosts) |
| Keep the live release and one rollback | [Enable automatic cleanup after successful updates](#keep-the-live-release-and-one-rollback) |
| Move an older Windows release to a vault | [Check dependencies and plan retirement](#retire-a-historical-windows-release) |

## Directory map

**These are live directory links.** Treat them as read-only. Never publish the administration directory, put it in a checkout, run recursive cleanup through it or follow its links in backups.

| Relative path | Windows target | Hosted Linux target |
| --- | --- | --- |
| `releases/current`, `releases/previous` | Approved full-commit folders | Launcher-selected release and designated rollback release |
| `runtime/current`, `runtime/previous` | Each release's own `.venv` | Shared `venv-*` when both requirements files match |
| `config` | `config` | `config` on grouped hosts, `state/config` on legacy hosts |
| `data`, `logs` | `data` and `data/logs` | `state` and `state/logs` on grouped hosts, both map to `state` on legacy hosts |
| `static` | `proxy/staticfiles` or `data/staticfiles` | `public-static/<active-id>` |
| `backups` | `data/backups` | `backups` |

The installed `portal.py` is the administration tool. Its local index, `layout.json`, records paths, commits and the tool digest. Keep actual host records private and never put credentials in this directory.

## Before installation

1. Use a trusted Python 3.12+ interpreter outside the managed releases, a reviewed copy of [the installer](../deploy/layout/portal_layout.py) and canonical absolute paths.
2. Choose a location outside the installation tree under an operator-controlled parent. Restrict the administration directory at creation. Test access using the actual service identity. If a sandbox maps users to the same identity, its file permissions cannot separate them.
3. Keep independent approval records elsewhere. Check the active release through the existing host controls and confirm the rollback release is compatible.
4. Run the offline tests from the reviewed repository, then rehearse on staging. Stop if any check fails.

```sh
python -B -m unittest scripts.tests.test_portal_layout scripts.tests.test_approved_release scripts.tests.test_retire_legacy
python -B -m unittest scripts.tests.test_hosted_linux scripts.tests.test_sync_windows
```

## Install the administration directory

Choose only the profile that matches your existing host controls.

### Hosted Linux

This profile is for a host with separate web and mail launchers. Check these inputs before installing the links.

| Input | Required evidence |
| --- | --- |
| Active release | Consistent references in `portal.env`, `manage-release.sh`, `run-web.sh`, `run-mail.sh`, `start-mail.py` and the static path in `deployment_settings.py` |
| Shared runtime | Both run scripts select one shared interpreter. Compare requirements and check installed packages separately. |
| Both release inventories | Each `releases/<id>` has a trusted `backups/pre-<id>/release.json` with a full lowercase `commit` and a `files` map from relative paths to SHA-256 hashes. Keep both receipts when rotating older backups. |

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

Confirm that `check` succeeds and `path current` prints the expected physical directory. Continue to [use and refresh](#use-and-refresh) or [group existing launchers](#group-existing-hosted-linux-launchers).

### Windows

Use elevated Windows PowerShell 5.1 with permission to create directory symlinks. The operator must enforce the Windows ACL. Set `$root` to the existing private host directory and `$python` to the trusted interpreter. Run from the reviewed repository.

- Check that `config\deployment.json` contains absolute `Active`, `Previous` and `State` paths.
- For each `releases\<full-commit>`, verify the receipt under the host root at `ops\release-<full-commit>.json`. Each receipt needs `commit` and a `sha256` file map. Use forward slashes in relative inventory keys. The source inventory excludes the release’s virtual environment.

Create the protected directory first. Inspect the owner and access list before continuing with installation.

```powershell
$ErrorActionPreference = 'Stop'
$admin = 'C:\TicketPortal-Admin'
if (Test-Path -LiteralPath $admin) { throw 'Review the existing directory first' }
$acl = New-Object System.Security.AccessControl.DirectorySecurity
$acl.SetSecurityDescriptorSddlForm('D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)')
[IO.Directory]::CreateDirectory($admin, $acl) | Out-Null
Get-Acl -LiteralPath $admin | Format-List Owner, AccessToString
```

Continue only if SYSTEM and Administrators control the directory and the service identity cannot modify it.

```powershell
& $python -I -B -S .\deploy\layout\portal_layout.py install --profile windows --root $root --home $admin
if ($LASTEXITCODE) { throw 'Installation failed' }
& $python -I -B -S "$admin\portal.py" check
if ($LASTEXITCODE) { throw 'Layout check failed' }
```

Verify both release slots before [manual refresh](#use-and-refresh) or [scheduled refresh](#automatic-refresh-on-managed-windows-hosts).

#### Scripts pinned to an old Windows interpreter

Use [approved_release.py](../deploy/layout/approved_release.py) only if the host has an independent `ops\ReleaseControls-v1\guard.py current` command that emits the approved deployment JSON.

1. Use a protected copy outside the releases. Pin the hashes of the bootstrap interpreter, resolver and guard from reviewed sources.
2. Invoke the resolver with `--root` and `--guard-sha256`. Require exit code zero and a single result before selecting its `.venv\Scripts\python.exe`.
3. Test the read-only database check before retiring any release. Keep the previous private script and approvals for recovery.

## Optional automation

### Group existing hosted Linux launchers

The [preparation tool](../deploy/layout/prepare_hosted.py) supports the original hosted launcher format. It writes a private candidate tree without changing the running installation. Use the trusted bootstrap Python, the [hosted Linux paths](#hosted-linux) and a new staging name. Set `PROXY_MODULE` to the existing local HTTPS adapter filename. Keep this output off Git and outside the public directory.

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

#### Rehearse the switch

1. Rehearse in isolation with both approved releases. Validate the administrative tool in a **separate, empty private directory outside the installation**. Use the reviewed tool version from the same preparation run. Its digest is pinned by the new mail launcher.
2. Adapt the private switch controller to use the new environment and operations paths, including the web process identity and `PYTHONPATH`. Keep release receipts, rollback data and non-public files in their original locations. Keep application and database backups together.

#### Switch under the maintenance lock

1. Wait for idle, pause just the portal and worker and verify a fresh backup. Place the prepared directories and entry points, preserve file modes and move existing logs to `state/logs`.
2. Refresh and verify the new administration directory before making it active at its configured path.
3. Run the host’s migration check and start web then mail. After successful normal startup, `ops/start-mail.py` runs the pinned `portal.py refresh` and propagates failures. Use the same startup sequence after every update, rollback and recovery. A status probe or background retry never changes links.
4. Check both slots, public login, CSS, attachments and a fresh inbox heartbeat before accepting the switch.

**If a check fails**, stop the affected portal processes, restore the saved launchers, log paths and administration directory and verify the former release. Keep historical scripts with their original path layout. For a later tool upgrade, update the launcher’s digest from the reviewed new installer.

### Automatic refresh on managed Windows hosts

The optional [scheduled task](../deploy/layout/install-refresh.ps1) runs the [synchroniser](../deploy/layout/sync_windows.py) every minute. It never initiates deployment. Use it only on managed hosts that already have all of the following.

- A private `ops\ReleaseControls-v1\guard.py` that validates both releases when called with `saved <path-to-deployment.json>`.
- Existing `ops\control.lock` and `config\update.lock` files used by the deployment controller.
- Windows symbolic link privileges and an administrator-controlled `tools\python312\python.exe`.

Existing private switching, boot, proxy and recovery scripts keep their original locations. The installed Windows administration tool may stay on its original reviewed version. Other hosts can [refresh manually](#use-and-refresh).

#### Set up and check the task

1. From elevated Windows PowerShell, copy `install-refresh.ps1` and `sync_windows.py` into the protected `ops\StandardLayout-v1` directory. Check both file hashes independently. Permit only SYSTEM and Administrators.
2. Use the [Windows installation paths](#windows). Set `$pythonHash`, `$guardHash`, `$portalHash` and `$syncHash` to the trusted SHA-256 digests from the approved host and reviewed package. Keep these values for later checks or removal.
3. Run each action in order. Inspect the result before continuing.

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

The task runs as SYSTEM with a three-minute limit and ignores overlapping starts. On a change, it takes the control and update locks in order, validates both releases with the host guard, runs `refresh` and checks the links.

| Observation | What to do |
| --- | --- |
| Host stopped, locked or pending | The task defers and retries on the next tick. Allow one scheduler interval after maintenance. |
| Changed tool or invalid approval | Stop and request operator review. |
| Zero task result | Check the actual current and previous links. A deferred run can also return zero. |

To disable automation, run `& $installer -Action Remove @options`. Wait for any active run to finish before retiring the two private helper files. Manual `portal.py refresh` and `check` remain available.

## Use and refresh

Run the installed `portal.py` with the trusted interpreter and `-I -B -S`. Coordinate all changes with the host operator and serialise them with release maintenance. Installing the layout requires no IIS reset, service restart, database migration or firewall change.

### Inspect the layout

- `check` validates both source inventories and directory links against the host’s records. Continue to use independent release approval, runtime checks and backups. Local inventories depend on trustworthy records.
- `path current` prints the verified physical directory. Other keys are `previous`, `current-runtime`, `previous-runtime`, `config`, `data`, `logs`, `static`, `backups`, `attachments` and `settings`. The last key finds the actual environment file, including Linux `portal.env`.

### After an update or rollback

1. Follow the host’s own switch procedure and independent health checks. Until refresh, links can still point to the former release and verification commands will fail.
2. For automatic refresh, confirm the result with `check`. Allow one scheduler interval after Windows maintenance finishes. For manual refresh, run `refresh` and then `check`.
3. On Linux the former current release becomes the default rollback slot after a switch. Use `refresh --previous <full-commit>` to designate a different verified rollback, then repeat `check`.
4. Verify HTTPS login, CSS, database, worker heartbeat and queue. On shared servers compare the original service and remote access checks too.

### Remove or upgrade the tool

`remove` validates the installed entries and removes only the links, tool and index. It leaves the empty administration folder and never recursively deletes targets. For an upgrade, remove the entries with the existing tool first, then run the reviewed installer in the same private empty directory. Stop and inspect foreign entries or unexpected links manually.

## Retire a historical Windows release

**Keep the current and previous releases available.** Before moving an older version, check services, processes, scheduled tasks, private scripts, pending changes and recovery procedures for dependencies. Preserve the original release receipts and a recovery copy of any changed helper. Keep historical controls intact and restore their releases before using those controls.

Use [retire_legacy.py](../deploy/layout/retire_legacy.py) with the host maintenance locks held and an empty, administrator-only vault outside the installation on the same volume. Set `$vault` and `$retired` to the approved vault and full lowercase commit. Repeat `--commit` for each additional release. Use the identical arguments for every action.

```powershell
$selection = @('--root', $root, '--vault', $vault, '--commit', $retired)
& $python -I -B -S .\deploy\layout\retire_legacy.py plan @selection
if ($LASTEXITCODE) { throw 'Review classification and inventories' }
```

| Action | Required check |
| --- | --- |
| `plan` | Review the classification and inventories before moving anything. |
| `archive` | Replace `plan` with `archive` to move the selected directories intact. Run `verify` and confirm each listed location. |
| `restore` | Reverse the move and run `verify` again. Independently validate the runtime before executing a restored copy. |

Check the exit code each time. After an interruption, review both locations and the manifest before repeating the intended operation. Never overwrite a collision.

The vault keeps `retirement.json`, source files and the original virtual environments. Verification checks source hashes, receipt hashes and environment metadata including file sizes and modification times. Moving these folders saves no disk space and supplies no off-host backup. Historical copies outside automatic cleanup still require review.

## Keep the live release and one rollback

[Automatic cleanup](../deploy/layout/retention.py) runs on the host after a verified update. Pushing to GitHub leaves running installations unchanged. Enable the procedure that matches your host. The standalone systemd and Windows production scripts do not generate the managed receipts described here.

| Event | Live | Rollback | Removed |
| --- | --- | --- | --- |
| Fresh installation | A | None | Nothing |
| First successful update | B | A | Nothing |
| Next successful update | C | B | A |
| Rollback | B | C | Nothing |

Use a private deployment root and serialize updates. Finish each switch and its checks before the next change. Cleanup ignores unrelated staged folders, older archives and previous failed attempts. It never selects targets by date or directory order. Keep configuration, logs, attachments, databases, approvals, release receipts and independent backups outside disposable releases. Rebuild an older release from its reviewed source and runtime before using historical controls that name it.

Run the disposable tests with Python 3.12 or later from the repository root. On Windows use a shell with symlink privileges.

```sh
python -B -m unittest discover -s scripts/tests
```

### Hosted Linux with one release

Use [the receipt-based hook](../deploy/layout/receipt_retention.py) with grouped launchers that use `state/start-web.lock`, a single `config/release.json` and no administration directory. The receipt must contain a full lowercase `commit` and a `files` map of relative source paths to SHA-256 hashes. Keep the receipt, scripts and release trees under operator control. The trusted system Python at `/usr/bin/python3` needs version 3.12 or later and read access to process information. The launcher uses `/usr/bin/sha256sum` to verify both helper files.

1. Start from one healthy release. Set `ROOT` to the canonical installation directory. From a reviewed checkout, stage the hook in a new private directory.

   ```sh
   umask 077
   /usr/bin/python3 -I -B -S deploy/layout/receipt_retention.py stage \
     --root "${ROOT:?}" --stage "$ROOT/ops/retention-review"
   diff -u "$ROOT/ops/start-services.sh" "$ROOT/ops/retention-review/start-services.sh"
   ```

2. Review the diff and verify both digests. Hold the exclusive startup lock, confirm the active receipt is unchanged and save the current launcher outside the release tree. Move the new `retention-v1` directory into `ops` first and replace `ops/start-services.sh` atomically last. Keep the directory private and the launcher executable. Restore the saved launcher under the same lock to disable cleanup.
3. During each deployment, preserve the hook when changing launcher paths. Use the normal backup and switch procedure to prepare the selected release, its trusted receipt and all launcher references. Pass the full outgoing and incoming commit IDs to the final startup step. The command starts the selected release and records the result. It does not download code or switch any paths.

   ```sh
   "$ROOT/start-services.sh" update "$OUTGOING" "$INCOMING"
   ```

   For a rollback use `"$ROOT/start-services.sh" rollback "$OUTGOING" "$INCOMING"`. Ordinary startup without arguments never prunes. A failed migration, web or mail check exits before the hook.

4. Verify the pair in `ops/retention-v1/slots.json`. The helper checks the source inventories, launchers and running processes. It can remove only an exact displaced source directory under `releases`. Shared static files, external virtual environments and everything under `state` stay in place. Review missing or inconsistent evidence before the next update.

### Grouped hosted Linux with an administration directory

Start with two verified releases and working administration links.

Use the reviewed private switch controller that holds `state/start-web.lock` across the update, health checks and recovery. From a trusted checkout set `ROOT` to the canonical host root and `PYTHON` to the trusted interpreter. Stage a new private pair, leaving the originals in place.

```sh
"$PYTHON" -I -B -S deploy/layout/prepare_retention.py --root "$ROOT" --stage "$ROOT/staging/retention-review"
```

Review the generated controller diff and the helper digest. Unknown controller formats or repeated installation require review. With the same exclusive lock held, save the original controller outside the releases, then atomically install the staged `retention.py` and `switch.py` in that order into `ops` with owner-only access. Release the lock and run `"$PYTHON" -I -B -S "$ROOT/ops/switch.py" preflight`. This validates the rollback target without switching. To disable cleanup, restore the saved controller under the lock before removing the unused helper.

Only a verified `update <full-commit>` can retire the former rollback and its matching static directory. The cleanup checks the source receipt, static contents, launcher and process references and both retained links. The runtime is shared and stays in place. Read the controller output for a retirement message or review warning.

### Managed Windows

Start with two verified releases and working administration links. Use the existing one-minute refresh task with the approved controller. It must produce the private `ReleaseControls-v1` completion, approval and test records. Copy the reviewed `retention.py` beside the protected synchronizer, restrict it to SYSTEM and Administrators, and add `$options.RetentionSha256 = $retentionHash` to the task options before installation. Use verified hashes of the exact installed bytes for the new synchronizer and helper. Omitting the helper hash keeps link refresh alone.

For an existing installation, check and save its task definition and private tools first. Between deployments, update the two scripts and helper and replace just the task action with the new `-SyncSha256` and `-RetentionSha256` arguments. Preserve the identity, triggers, working directory and settings. Run `Check` and `Sync` with the updated options and verify the next scheduled result. Restore the saved scripts and action together to undo the change. No shared services need restarting.

The job requires an approved manifest, both maintenance locks, a verified refresh, a matching completed change and the prior approvals. The completion marker must match `assets.json`. Its `before` and `after` SHA-256 values must match the exact bytes of `before.json` and `after.json`. Missing or inconsistent evidence stops cleanup. The retired release includes its private `.venv`. Changed dependencies, unexpected runtime files or active references require review. Never store independent data in a release environment.

### After each update

Verify web and mail health and inspect controller output or task history. Where the administration directory is installed, run `portal.py check`. If cleanup fails, the successful deployment stays live.

The helper moves the selected paths to private staging, checks both retained slots and compares every moved tree with its original inventory, including file contents. If a check fails before deletion, it attempts to restore all moved paths. During removal it rechecks each listed file before deleting it and leaves unexpected files in place.

Inspect any `retiring-*` remnant in private staging, `retention-v1` or `StandardLayout-v1` after an interruption. A partial deletion is not a usable backup. Idle runs do not retry deletion. Investigate warnings and reconcile any extra copy before another deployment.
