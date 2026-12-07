# Support ticket portal

Main application: Django 5.2 LTS, Python 3.12, PostgreSQL 14+ and server-rendered HTML.

For plain-language instructions on production preparation, credentials, startup/shutdown, migration, backup, restore, data retrieval and safe feature changes, see the [Ticket Support System owner and server guide](docs/owner-and-server-guide.md). The [3 November Desktop migration record](docs/migration-20261103.md) identifies the active installation and retained recovery copies.

## Local setup

On this configured Windows machine, run `powershell -File .\start-local.ps1` from the main project folder. It checks/starts PostgreSQL and ClamAV before Django; `-CheckOnly` verifies dependencies. The existing runtime is linked through `.local/user-runtime`; private attachments are stored in the main projectâ€™s `private-attachments/` folder. On another machine, configure a runtime in the project folder or pass `-Runtime` with the folder containing `.local/dev-env.ps1`. An explicitly supplied runtime must exist.

1. Create a Python 3.12 virtual environment: `python -m venv .venv`, activate it, then `python -m pip install -r requirements.txt`.
2. Create a PostgreSQL database and dedicated user. Set the environment variables listed in `.env.example` in your shell; the app does not automatically load `.env` files. Use a random `DJANGO_SECRET_KEY`. Set `DJANGO_DEBUG=1` only locally.
3. Run `python manage.py migrate`, then `python manage.py createsuperuser`.
4. Run `python manage.py runserver 127.0.0.1:8000` and sign in. New accounts must change their initial password before continuing.
5. In Administration, create a company, then add users with a username, company and unique email address. New users default to Customer; the optional role selector also supports Staff and Admin (superuser). The initial password is generated and shown once after saving. The role selector manages Django superuser status and the internal `Support` group; `is_staff` alone does not grant portal permissions. Only superusers manage accounts, groups and companies.

Keep the PowerShell window open while using the portal; press Ctrl+C to stop it. The launcher prevents duplicate runs, supervises the web/deadline processes, retains dated logs, and runs an encrypted backup when due (every seven days, latest ten successful copies). See [runtime supervision and backups](docs/operations.md#local-runtime-supervision-and-backups). Code changes require a restart because the supervised web server disables Django's auto-reloader. If the launcher reports pending migrations, follow the [backup and migration procedure](docs/stage6-local-pilot.md) before restarting.

## Accounts and recovery

Share the generated initial password through a secure channel if email is unavailable. The portal also queues a welcome email; it sends when SMTP is configured, enabled and the mail worker runs. For later recovery, customers can use **Forgot password?** when email works. Otherwise, verify identity outside the portal and use the user's password change link in Django admin; the next login requires another password change. Administrators can permanently delete unused accounts. Accounts referenced by ticket or audit history must be disabled instead; deletion is blocked with guidance. Your signed-in account cannot be deleted. Customers can see their organisation's ticket rows, but only open their own case details, messages and files.

Customers, Staff and Admin can edit their own name, email, phone, position and department in **Settings â†’ Profile**, including portal font and text-size preferences with an immediate preview. Each account can choose its display time zone, defaulting to **Asia/Kuala_Lumpur**. Ticket identity snapshots remain historical and exports remain in UTC.

## Case lifecycle

See [case-lifecycle.md](docs/case-lifecycle.md) for the current status rules, migration mapping and admin-only solution timeout. Automatic closure starts disabled. The normal launcher checks configured deadlines every 60 seconds and also processes email when `.local/mail-env.ps1` enables it with an SMTP host, sender and portal URL. Missing or incomplete mail settings skip email. Ctrl+C stops the portal and its worker together; no second terminal is needed.

## Verification

`python manage.py test accounts tickets`. The PostgreSQL test user needs permission to create a test database; production users should not have that permission. Run `python manage.py check` and `python manage.py makemigrations --check --dry-run`.

## Portal features

- Signed-in customer and support portals, first-login password change and administrator-only account provisioning.
- Structured tickets with three description sections, optional issue date, requester priority, identity snapshots and staff-managed functional module choices.
- Atomic claiming, shared classification edits, private priority overrides, owner/admin handover and audited release of active cases when an owner is deactivated in Administration.
- Customers can open only their own cases. They can see ticket rows for others in the same organisation without access to those case details. Staff-only priority and handover information never appears in customer pages or public update timestamps.

Use the **Collapse sidebar** icon beside the logo and the **Expand sidebar** icon in the top bar to switch between the full sidebar and a compact icon rail with hover/focus captions; the choice is remembered in your browser. The sidebar animates unless reduced motion is enabled; short screens allow the navigation to scroll. **Waiting** expands to Awaiting support, Awaiting customer and Awaiting third party. **Settings â†’ Categories** and **Settings â†’ Functional modules** let Admin and Staff add, modify or remove independent classification choices. Remove permanently deletes a configured choice; existing cases retain its last label. Reporting schema v5 includes both classification IDs and labels, including labels of deleted choices. Search covers reference, subject and permitted descriptions and conversation content. Click a table header to sort; only the active column shows an arrow.

Use **Claim case** to take responsibility, **Classification** to help any teammate's case, and **Handover** to transfer your case with an internal note. Only the owner or an administrator can transfer ownership. On stale forms, copy any retained draft, reload to review current state, and submit again deliberately. Staff can sort the queue by effective priority; customers retain their submitted priority and public ordering.

Administrator deactivation must use Administration or `accounts.workflow.set_user_active`; direct SQL/bulk updates bypass audited workflow. Completed-case ownership remains historical. Ordinary accounts cannot access account administration, even with `is_staff` set.

Public replies, internal notes, private scanned attachments, customer handoff, solution confirmation, final closure, response queues and permission-controlled CSV reporting are implemented. See [operations](docs/operations.md) for scanner setup and [data dictionary](docs/data-dictionary.md) for export schemas and metrics; the [current lifecycle](docs/case-lifecycle.md) documents revised status values and metric meanings. Approved image, PDF and text attachments can be previewed from either case dialog, with the same access checks as downloads. New tickets open in a compact dialog while retaining the structured fields and requester selection. Stage 7 adds provider-neutral SMTP/IMAP email for password resets, acknowledgements, public replies and incoming requests. Email is disabled until a mailbox is configured; see [email setup and worker](docs/stage7-email.md).

## Deployment boundary

The portal is a local pilot awaiting production acceptance. Stage 6 provides local HTTPS, shared login throttling and verified recovery; staff and customer acceptance and public hosting are still pending. Waitress is pinned for a Windows-compatible production WSGI server; serving static files and TLS belongs to the selected host. Never expose the development server publicly.

## Design

See the [portal design guide](DESIGN.md) for shared layout, styling and wording conventions.

## Case workspace

Settings has separate Categories and Functional Modules pages for Staff and Admin. Both support add, modify, and permanent removal. Removal preserves case labels and audit history while clearing the deleted lookup reference. Functional Modules are listed alphabetically without a sort-order input. Case details and events are collapsed initially, and the conversation opens in a centered dialog with a compact right panel. Direct case links remain available.

Case dialogs use role-specific panels: Staff see case management; Customers see their next step without internal case ownership. Each metadata field is shown once, with extra dates/company information behind More details. Conversation comes first, followed by the composer and collapsed history/attachments. Shared portal styles use consistent focus, validation, spacing and mobile controls.

Administrators can delete companies without deleting associated user accounts or cases. Company links are cleared; ticket company-name snapshots preserve historical reporting. Reassign affected users to a company before they submit a new ticket.

New ticket requesters must be active Customers. Staff and Admin select a customer; name and company update immediately without reloading the form or clearing the draft. Use **Open in new tab** inside the new-ticket dialog to create a case separately. The standalone page uses separate details and writing columns on wide screens and omits the redundant new-tab link. Narrow screens stack the sections. The Scenario, Expected result and Actual result tabs and the public/internal case composers share bold, italic, underline, lists, alignment, font, size, text/highlight colours, and undo/redo tools. Basic formatting is sanitized before storage and display; older descriptions remain plain text. CSV descriptions and messages remain plain text for analysis.

Admins manage **Settings â†’ Upload & Storage Policies**: allowed file types, per-file size, files per submission/message, total submission size and total case storage. Staff can open the same controls under **Manage case** to save a case-specific exception with an internal reason, or restore admin defaults. Upload forms show the effective limits. Policy changes are audited and never delete existing files. Settings sections include brief captions; coloured sidebar icons have hover/focus descriptions.

New-ticket requester and company text can be edited with the pencil buttons; these are ticket-specific labels, while the customer account and company links still determine access. Contact details appear under **More details** in both case panels. Staff ownership stays private; public reply authors remain visible. Attachments support drag-and-drop or file selection, with transfer progress below the upload area followed by a scanning status. The existing picker still works without JavaScript.

Upload policies now use decimal **MB (1,000,000 bytes)** and support common images, PDF, Word/RTF, Excel/CSV, PowerPoint, OpenDocument, text/logs, JSON/XML, ZIP/7z/RAR, and audio/video files. Default policies that still had the original four formats expand to these formats; customized restrictions and case overrides remain. Browser-supported images, PDF and text have previews; other formats offer a download to open in their application.

Queue summary counts use the same queue and filters as the case table. The table and case panel share an hours/minutes awaiting-reply label for Awaiting support; internal notes and ownership changes do not clear it. Requesting a customer response or proposing a solution clears the wait. Claim case uses a compact outlined button beneath the assignment label.

For a local **case-only** demo reset, back up the database and private attachments, then run `python manage.py reset_demo_cases --confirm-reset` with DEBUG enabled. This replaces case records with thirty realistic examples using existing active customer/support accounts; users, companies, roles, categories, functional modules and global policies remain unchanged. Example-case emails are suppressed even when email is enabled. Private attachment bytes are not deleted by the reset command. Never use it against production data.

## Stage 6 local pilot

Security hardening, a restricted local HTTPS pilot, and encrypted database/file recovery tools are available. See [Stage 6 pilot and launch gates](docs/stage6-local-pilot.md). Public deployment still requires the launch checks in the pilot guide.

## Windows, macOS and Linux

Use `start-portable.bat` on Windows or `sh ./start-portable.sh` on macOS/Linux with Docker installed and running. The container option retains deadline workers, encrypted weekly backups and malware scanning, and uses separate data from the bundled Windows runtime. See [cross-platform startup and safe data transfer](docs/portable.md). Copying the code folder alone does not move Docker's stored cases.

The native Windows launcher now advertises only active physical LAN adapters with gateways, excluding virtual and link-local addresses.

## Queue controls

The home queue exports its full filtered selection directly as a tickets CSV, using the existing reporting permission. Created on or after / Created on or before dates under More filters are inclusive in the signed-in user's display time zone and apply to both the queue and export. Invalid ranges display an error and cannot export an unfiltered dataset. Pagination defaults to 100 entries; change it to 1â€“500 under the table. Exports include all matching rows across pages.

Use the sun/moon icon beside the role badge to switch light/dark mode; light mode is the default and the browser remembers an explicit preference. Urgent effective priority highlights the full row and adds an attention label for Staff/Admin only. Keyboard focus indicators remain visible. ClamAV signature scheduling is documented in [operations](docs/operations.md).

Support and administrators can download the case conversation as HTML or JSON under **Case records → Export conversation**. Transcripts include internal notes and exclude attachments. The case-dialog header offers **Open in a new tab**, aligned with the subject; the standalone page omits this control.
