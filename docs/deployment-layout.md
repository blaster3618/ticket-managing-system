# Shared deployment layout

[Production checklist](production.md) · [Windows](windows-production.md) · [Linux](linux-production.md)

Use this optional administration directory on an **existing managed installation** with two verified releases. It provides the same names and commands on both platforms. The boot task, web proxy, worker and recovery controls continue to use their original paths. New installations should first follow the platform guide.

| Relative path | Windows target | Hosted Linux target |
| --- | --- | --- |
| `releases/current`, `releases/previous` | Approved full-commit folders | Launcher-selected release and designated rollback release |
| `runtime/current`, `runtime/previous` | Each release's own `.venv` | Shared `venv-*` when both requirements files match |
| `config` | `config` | `state/config` |
| `data`, `logs` | `data` and `data/logs` | Both point to `state` |
| `static` | `proxy/staticfiles` or `data/staticfiles` | `public-static/<active-id>` |
| `backups` | `data/backups` | `backups` |

**These are live directory links.** Treat them as read-only. Never publish the administration directory, put it in a checkout, run recursive cleanup through it or follow its links in backups. Keep secrets and actual host records private. The installed `portal.py` and `layout.json` contain the tool and a local index of paths, commits and the tool digest. Never put credentials in this directory.

## Before installation

Use a trusted Python 3.12+ interpreter outside the managed releases, a reviewed copy of [the installer](../deploy/layout/portal_layout.py) and canonical absolute paths. Keep the administration directory outside the installation tree, under a parent controlled by the operator. Restrict it at creation. Test access using the actual service identity. If a sandbox maps users to the same identity, its file permissions cannot separate them. Keep independent approval records elsewhere.

Check the active release through the existing host controls and confirm the rollback release is compatible. Run the offline tests from the reviewed repository, then rehearse on a staging host.

```sh
python -B -m unittest scripts.tests.test_portal_layout scripts.tests.test_approved_release scripts.tests.test_retire_legacy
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

## Use and refresh

Run the installed `portal.py` with the trusted interpreter and `-I -B -S`. Coordinate all changes with the host operator and serialize them with release maintenance.

- `check` validates both source inventories and the directory links against the host's records. Local inventories depend on trustworthy records. Continue to use independent release approval, runtime checks and backups.
- `path current` prints the verified physical directory. Other keys are `previous`, `current-runtime`, `previous-runtime`, `config`, `data`, `logs`, `static`, `backups`, `attachments` and `settings`. The last key finds the actual environment file, including Linux `portal.env`.
- After a successful **update or rollback**, run `refresh` and then `check`. Until refresh, links can still point to the former release and the commands that check them will fail. On Linux the former current release becomes the default rollback slot after a switch. Supply `refresh --previous <full-commit>` to designate a different verified rollback. Follow the host's own switch procedure, including independent health checks.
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
