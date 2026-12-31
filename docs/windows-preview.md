# Test the Windows installer on a clean PC

[Project home](../README.md) · [All guides](README.md) · [Maintenance](maintenance.md#installer-managed-windows-portal) · [Build and qualification](developer.md#installer-qualification)

Use this checklist to test the published Windows release or a GitHub Actions preview. The clean-PC test covers the Windows administrator prompt, file locations, shortcuts, sign-in and recovery.

> [!WARNING]
> Use a **disposable Windows x64 PC or VM** running Windows build 17763 or later, with no existing portal. Use fictional accounts, files and passwords. Keep company databases, backups, keys and email credentials off this machine. CI previews have no release approval.

[Verify the download](#1-verify-the-download) · [Install](#2-install-an-empty-portal) · [Test cases](#4-test-a-case-and-its-privacy) · [Restore](#5-prove-that-recovery-works) · [Maintenance](#6-test-repair-removal-and-reconnection) · [Report results](#7-report-the-results)

## 1. Verify the download

**Published v1.0.0.** [Verify the release signature and checksum](maintenance.md#verify-the-windows-release), record the release tag and installer digest, then continue to [install an empty portal](#2-install-an-empty-portal). Keep all four release files together. Repeat the checksum check **on the test PC after copying**.

**GitHub Actions preview only.** Use the following steps for a specific CI build. Its `build-manifest.json` records packaging details. Stable releases use a separate signed `release-manifest.json`.

1. Sign in to GitHub and open [Portal checks](https://github.com/blaster3618/ticket-managing-system/actions/workflows/checks.yml). Select the successful run for the exact branch and commit under test that completed **Build unsigned Windows preview**. Record the run number, attempt and commit.
2. In the job log, find **Unsigned, unapproved preview**. Keep the full SHA-256 value for comparison. From the run summary, download `TicketSupport-<version>-build-<run>-<attempt>` under **Artifacts**. GitHub retains this artifact for seven days.
3. Extract the ZIP to a new folder. Expect `TicketSupportSetup-<version>-x64.exe`, `SHA256SUMS.txt` and `build-manifest.json`. In the manifest, compare `build_commit` with the selected run. The packaged application's pinned `source_commit` can differ. Both `signed` and `approved` should be `false`.
4. Open PowerShell in the extracted folder and run the check below. It reads the files without starting Setup.

```powershell
$setup = @(Get-ChildItem -File -Filter 'TicketSupportSetup-*-x64.exe')
if ($setup.Count -ne 1) { throw 'Expected exactly one installer.' }
$hash = (Get-FileHash -LiteralPath $setup[0].FullName -Algorithm SHA256).Hash
$records = @(Get-Content -LiteralPath .\SHA256SUMS.txt -ErrorAction Stop)
if ($records.Count -ne 1 -or $records[0] -ne "$hash  $($setup[0].Name)") {
    throw 'Checksum or filename mismatch.'
}
$hash
```

Setup also handles removal. Keep the verified executable for later changes. Compare all 64 characters of the printed hash with the job log and the manifest’s `sha256`. Uppercase and lowercase are equivalent. **Stop if anything differs, a file is missing or the build cannot be verified.** A checksum checks the copy. It cannot establish the publisher’s identity.

## 2. Install an empty portal

- [ ] Use a regular Windows session with permission to approve elevation. Record your Windows edition and build using `winver`. The [Microsoft Visual C++ x64 runtime](https://aka.ms/vc14/vc_redist.x64.exe) is required. If Setup reports it missing, install it from Microsoft, then reopen Setup.
- [ ] Double-click the verified **Setup** executable. Record any warning and review the administrator prompt. Proceed only if this test is permitted. If Windows policy or antivirus blocks it, stop and report the message. Keep security controls enabled.
- [ ] Choose **Install a portal > Install a new portal**. If Setup detects a portal or retained data, stop and check that you are on the clean machine.
- [ ] Keep **Web port** at `8080` if free, or choose an unused port from `1024` to `65535`. Substitute that port in all addresses below.
- [ ] Verify **Start manually** and **This computer only** are selected. For the optional sign-in test, choose **Start automatically after Windows sign-in**. Check the desktop shortcut choice. Review the summary, install and leave **Open Ticket Support System** selected on the finish screen.

Complete the first local test without configuring a domain, public access, an email provider, Docker or a separate database server.

### Built-in Administrator test for this preview

Repeat the clean installation in a separate disposable Windows session already using the built-in Administrator. A renamed account works too. Double-click Setup normally. Windows may omit the approval prompt. Leave UAC, group policy and antivirus unchanged. Setup uses Windows Basic User for private data, shortcuts and portal processes. If Windows cannot supply limited rights, stop and record the error. Other administrator accounts still require a regular launch.

Check the Finish button and the Start menu shortcut in the same session. In Task Manager, enable the **Elevated** column under **Details**. Check that the new portal's Python and PostgreSQL processes show **No**. Verify that the setup code dialog appears and that Stop, Repair and Uninstall work from this account. Keep a verified copy of the exact installer used for the test.

This installs a separate local portal. It does not update an existing [Windows production deployment](windows-production.md#existing-yarp-installations) or take over its HTTPS address.

## 3. Create the first administrator

1. If the launcher did not open, choose **Ticket Support System** in the Start menu. Allow up to two minutes for the first start.
2. Select **Copy code and open setup**. Paste the private code into **Setup code**, enter a fictional username, email and unique test password, confirm the password and select **Create administrator**. Keep the code out of screenshots.
3. Sign in at [the local address](http://127.0.0.1:8080/). Use a private browser window to check that the first-administrator link has disappeared. Open the shortcuts again and confirm they reach the same portal.
4. Check **Settings → System → Database and backups**. Expect no pre-existing cases or company accounts. Stop if you find any. Record counts only.

| Check in File Explorer | Expected contents |
| --- | --- |
| `C:\Program Files\Ticket Support System` | `Application`, `Runtime`, `Launchers` and `Manifest.json` |
| `C:\ProgramData\Ticket Support System` | Private data including `Configuration`, `Database`, `Attachments`, `Backups`, `Logs` and `Recovery` |

Paste the path into File Explorer if `ProgramData` is hidden. Keep the private folders on the test computer.

## 4. Test a case and its privacy

Use separate browser profiles or sign out between roles. Leave mail delivery off.

Under **Settings → Workspace → Default portal logo**, upload a synthetic wide image. Check that a group without a photo inherits it and a group with a photo keeps its own. Replace and remove the default, then confirm the sidebar shows **Ticket Support** for an unbranded group. Check that neither logo overlaps the collapse button and the sidebar width stays the same in both themes.

| Step | Expected result |
| --- | --- |
| [Create a test group, company, support account and two unrelated customers](administrator.md) using fictional addresses such as `alex@example.invalid`. | Each account signs in with the intended role. The second customer has no access to the first customer’s cases. |
| As the [first customer](customer.md), submit **TEST-01** with a small permitted test attachment. Save the case address. | The case appears in the customer’s list and the assigned team’s queue. |
| As [support](support.md), claim it, add an internal note, reply publicly and propose a solution. | The first customer sees the reply and solution. The internal note stays private. |
| Open the saved address as the unrelated customer. Return as the first customer and confirm the solution. | The other customer cannot view the case. The first customer sees **Closed** and can still open the attachment. |
| Disconnect the test PC from the network and refresh the local page. | The portal remains usable locally. |
| If sign-in startup was selected, restart Windows, sign in to the same Windows account and wait up to two minutes. Open the local address directly **before using a shortcut**. | The portal starts after sign-in. The account, **TEST-01**, its replies and the attachment remain available. |

### Optional LAN and boot test

After the local checks pass, use **Modify installation > Change startup and network access**. Stop the correct portal. Follow the [fixed IP and firewall steps](../README.md#use-a-fixed-ip-on-a-trusted-lan) on a trusted test subnet. Select **Start automatically when Windows boots, before sign-in**. Verify the reserved address and startup choice in the summary.

- [ ] From another device, check login at the reserved address before and after reboot while the host remains at the Windows sign-in screen. Confirm that PostgreSQL stays local.
- [ ] Sign in on the host. Confirm the Start menu opens the same portal and Task Scheduler shows one limited task for this portal. Check that the sign-in shortcut is absent.
- [ ] Change to **Start manually** and **This computer only**. Remove the test firewall rule. Reboot and verify the portal stays stopped until opened, then accepts local access only. Check that the portal boot task has been removed.

## 5. Prove that recovery works

**Use only this disposable test portal.** The restore replaces its current records and signs everyone out.

1. As superuser, open **Settings → System → Database and backups**. Select **Check again** and record the case and user counts.
2. Choose **Back up now**. Wait for success and **Checksum verified**, then **Download** the encrypted `.age` file. Keep a separate secure copy of `C:\ProgramData\Ticket Support System\Recovery\backup-identity.txt`.
3. Create a second case named **AFTER-BACKUP**. Verify it appears. This makes the effect of the restore visible.
4. Return as superuser. Select **Restore from file**, choose the downloaded archive and the matching key, enter the **current** administrator password and type `RESTORE`. Select **Restore database** once. Wait for completion.
5. Sign in with the administrator credentials from the **backup date**. The original counts should match. **TEST-01**, replies and the attachment should be intact. **AFTER-BACKUP** should be absent and automatic email off. If any check fails, stop here and keep the test files private.

## 6. Test repair, removal and reconnection

### Stop for maintenance

Finish active work and save a verified backup and separate key. Closing the browser leaves background processes running. Select the correct installation and **Stop portal and workers**. Verify the local address is unavailable. An active backup or an unidentified process can block shutdown. Wait for the backup to finish or close the verified launcher manually. Leave the database PID file in place. Other installations should stay running.

### Repeat Setup on the same test PC

Use the same verified executable and Windows account. Choose **Standard installation** when asked for the original installation type.

| Order | Choose | Verify before continuing |
| --- | --- | --- |
| 1 | **Modify installation > Repair the current installation** | Reopen the portal. Confirm the original login, counts, **TEST-01** and attachment. [Stop for maintenance](#stop-for-maintenance) again. |
| 2 | **Modify installation > Uninstall and keep all data** | Run the same verified Setup file or the Start menu uninstall shortcut. Confirm the target. Check that the application and its shortcuts are removed. The data folder, database, attachments, backups and recovery key must remain. Leave them in place. |
| 3 | **Install a portal > Reinstall using existing data** | Browse to the retained folder. Compare the database path, companies, tickets and last backup before accepting. Reopen the portal and sign in with the same administrator. Check the counts and attachment again. A new first-administrator prompt is a failure. |

Reconnection uses the retained files. The archive restore in step 5 tests a different recovery path. Test **Upgrade an existing installation** only with a compatible older installation. **Migrate an existing portal (PostgreSQL 17)** requires a separate, stopped native PostgreSQL 17 test portal. Mark both as skipped if those fixtures are unavailable. See [installer maintenance](maintenance.md#installer-managed-windows-portal).

## 7. Report the results

Copy this form into the test report. Use **Pass**, **Fail** or **Skipped** with a reason for each skipped check.

```text
Windows edition, version and build —
Release tag or preview version, GitHub run and attempt where applicable —
Installer checksum and method of verification —
Administrator prompt, runtime prerequisite and installation —
Port, Start menu, desktop shortcut and first sign-in —
Empty database and separate program/data folders —
Customer, support, private note and unrelated customer checks —
Default logo, group override and removal if available —
Offline use and automatic start after sign-in —
Optional fixed LAN address and boot before sign-in —
Backup, restore and attachment (counts before and after) —
Repair / uninstall with data kept / reconnect —
Upgrade / import if applicable —
First failed step, local time, exact error and what happened next —
```

For a failure, include a cropped, redacted screenshot or a few relevant lines from the newest launcher log under `C:\ProgramData\Ticket Support System\Logs`. Omit personal details, private paths, passwords, setup codes, tokens and keys. Never attach the database, backups, configuration files or complete logs.
