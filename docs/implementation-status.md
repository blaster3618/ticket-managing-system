# Implementation status — stages 1–7

Stages 1–6 are integrated into the main project. Stage 7 adds provider-neutral SMTP/IMAP email, password resets, verification and incoming-mail review. Human pilot acceptance, public hosting/backup gates and live mailbox acceptance remain open. Email is disabled until configured; see [email setup](stage7-email.md).

## Current portal behavior — 9 October 2026

Category and SAP Business One Functional Module are separate, editable classifications. The sidebar groups **Pending Support**, **Pending Customer** and **Pending for third party** under collapsible **Waiting**. The **After reply** choice defaults to **Keep current status**. See [case lifecycle](case-lifecycle.md) for transitions and the admin-configured solution timeout.

Admins add a customer in Django admin with username, company and a unique email; the role defaults to Customer. A generated initial password is shown once and a welcome email is queued. The account works before email is configured, and the user completes their profile after the required first password change. For later recovery, an admin can set a replacement password in Django admin when email is unavailable; the user must change it at next login. See [email setup](stage7-email.md).

Customers can see ticket rows from their organisation, but can open only their own case details and files. Search includes case subject/reference and permitted description and conversation content; other requesters' private content is excluded. The current [reporting dictionary](data-dictionary.md) describes schema v5. Dated sections below record earlier implementation and verification; their old status names, test counts and screenshots are historical.

## Delivery

| Stage | Result | Evidence |
|---|---|---|
| 1 | Provisioned accounts, company profiles, sign-in, mandatory first password change, administrator restrictions and Variant A shell | Six account tests and real customer/support sign-in in Edge |
| 2 | Structured ticket submission, scoped lists/detail/search, staff submission on behalf, three description tabs, component settings and audit records | Nine creation/settings tests; browser checks for submission, keyboard tabs, retained text, 390px layout and JavaScript-disabled operation |
| 3 | Atomic claims, collaborative classification, private priority, owner/admin handover, deactivation release and readable history | Workflow/privacy/rollback/admin tests and real PostgreSQL concurrency checks; browser flow with two staff accounts and one requester |
| 4 | Public/internal conversations, private scanned files, waiting, resolution, closure, explicit reopen and duplicate handling | Lifecycle, privacy, concurrency, scanner/storage failure tests; full Edge lifecycle and real ClamAV clean scan |
| 5 | Response queues, shared filters, permission-controlled structured CSV datasets and dictionary | Export grain, authorization, formulas and metrics tests; Edge queues/downloads and pandas import/joins |
| 6 | Local pilot security, login throttling, encrypted matched database/file backups and restore rehearsal | [Local pilot evidence and remaining launch gates](stage6-local-pilot.md) |
| 7 | SMTP/IMAP TLS, password reset/address verification, public-message outbox, authenticated inbound processing, staff review and admin retry | 132 application tests passed; real local TLS SMTP/IMAP threaded reply and deduplication passed; Edge checked Admin/Staff/Customer, reset requests and mobile layout. External mailbox acceptance pending. |

## Earlier stage verification (historical)

- `python manage.py test --noinput`: 52 tests passed on PostgreSQL 17.11.
- `python manage.py check`: no issues.
- `python manage.py makemigrations --check --dry-run`: no migration drift.
- `node prototype/check.cjs`: both existing prototype suites passed. These do not validate deferred production functionality.
- Real Edge workflow: staff A claims, staff B changes classification/private priority, A hands over to B, requester sees only public data.

- Edge stage 4 flow verified private note/file denial, public replies, waiting, handover, resolution, thank-you without reopening, confirmation and explicit reopening.
- Edge stage 5 checked all queues, filtered downloads and 390px layout.
- pandas 3.0.1 imported one ticket, three messages and two scanned attachments; stable-key joins, quoted Unicode/multiline content, and 600/1,800-second response/resolution metrics passed.

## Independent review and fixes

A fresh reviewer inspected the full branch against stages 1–3. Both Important findings were fixed:

1. Reciprocal staff-created tickets could deadlock through requester row locks and deferred author foreign-key checks. A two-connection PostgreSQL test reproduced `deadlock detected`; locking actor/requester rows in ascending ID order makes all twelve simultaneous submissions succeed.
2. Activity history exposed machine names and raw IDs instead of explaining changes. It now displays human-readable summaries, stores owner/classification labels alongside stable IDs, and retains those labels after later renames. The handover-history regression failed before the fix and passed afterward; public history is also checked.

No review findings remain deferred within stages 1–3.

A fresh stage 4–5 review found one Important issue: reopening could race with account deactivation, retaining an inactive owner. A two-connection PostgreSQL regression reproduced the invalid In progress state before the fix. Reopening now locks the actor and observed owner in stable order before the ticket, rejects a concurrently changed owner, and clears inactive ownership. The regression passes. No further Important findings were identified; review was static, supplemented by the implementer’s tests and browser checks. No stage 4–5 findings are deferred.

## Earlier execution decisions and boundaries (historical)

- Used PowerShell/Python bookkeeping in the isolated worktree instead of Bash task helpers, which expect Task headings. The plan checklist and this committed record preserve the evidence; automatic helper completion gates were not used.
- Private attachments use synchronous ClamAV scanning with a 60-second timeout per file. Five files/50 MiB per initial ticket or message, 10 MiB each. Failed scans retain slots for retry; rejected/storage-failed uploads allow replacement. Size host timeouts for scanning latency.
- An existing inactive category/component may be retained while staff changes the other classification. Selecting another inactive choice is rejected. Retired labels need explicit replacement when that is desired.
- Account deactivation releases active ownership. Removing only the Support group is a separate administrative action; reassign those cases explicitly. Completed cases retain historical owners.
- Component settings serialize writes to protect uniqueness and the fallback. They do not have ticket-style stale-form detection; the most recent submitted settings overwrite earlier values.
- CSV selection is frozen per download, not across independent requests. Concurrent changes can require re-export; this limitation is documented on the reporting screen and in the dictionary.
- At this stage, launch protections, complete backup/restore acceptance and mail were scheduled for stages 6–7. The later local pilot and email work are described above; local checks still do not establish public production readiness.

## Earlier local preview (historical)

The earlier development preview used `http://127.0.0.1:8000/` and a password-protected PostgreSQL instance bound to localhost port 55439. Local data, environment, binaries and demo credentials are ignored under `.local/`; none is committed. The October 2026 full demo reset replaced accounts and settings, so earlier sign-ins no longer apply. Do not reuse local demo credentials in production.

The reproducible setup for another machine is in README.md and .env.example; local PostgreSQL binaries and demo data are not required project dependencies.

## Portal refinement — 2026-09-29

The portal then followed the selected Variant A sidebar, top bar, summary and table layout. The sidebar could be hidden/restored by keyboard and remembered the choice; navigation remained available without JavaScript. At that stage, Component was the single editable classification. Categories and Functional Modules are now independent, as described in the current behavior above.

Admin account management presents exactly Admin (superuser), Staff and Customer. Existing superusers and Support group members retain access; other accounts are Customers. The earlier Components Configuration supported add, modify, removal from future selection and reactivation. Current Settings has separate Categories and Functional Modules sections with permanent deletion that preserves labels on existing cases.

Verification: all 55 PostgreSQL tests pass, with clean system and migration checks. Regression tests cover one-field forms, removal permissions/history and the three-role admin forms. Edge checked both customer/staff layouts, persistent keyboard sidebar toggle, add/modify/remove, customer denial, 390px width and navigation without JavaScript.

### Conversation and navigation refinement

Case detail now follows the prototype `.case` layout: conversation with author avatars, highlighted internal notes, a public/internal composer with keyboard tabs, and a case metadata/actions column. Drafts remain in separate forms when switching audiences; without JavaScript both permitted composers remain usable. Customers never receive the internal composer or private messages.

At this stage, the sidebar placed the collapse icon beside the logo and used an expand icon when hidden. Its links included Needs Response and Completed before the current grouped Waiting navigation and Closed label. Edge checks passed for both roles, focus transfer, remembered sidebar state, keyboard audience tabs, retained drafts, customer privacy and 390px overflow. Django regression coverage included the role-specific case panel and exact staff navigation.

Settings navigation refinement: one Settings link sits beneath the profile at the sidebar bottom, following the prototype profile grouping. Configuration, reports, administration and password options live on the role-scoped Settings page. Verified with 57 passing Django tests and Edge checks for both roles, vertical placement and mobile width.

UI/UX refinement: consistent decorative outline SVGs replace font-based logo/settings symbols and identify workspace navigation. Breadcrumbs reflect the queue, ticket reference or settings page with an accessible current-page label. Conversation now has a semantic level-two heading, larger message/activity text, and 16px mobile form controls. Settings remains below the profile. Verified with 58 passing Django tests, clean system checks and Edge coverage for both roles, keyboard composer tabs, customer privacy, 375px portrait and landscape layout.

Search/table refinement: compact search, Component and Priority controls matched the supplied screenshot, with filtered ticket count at the right. Search then matched reference, subject and requester snapshot name; current search also includes permitted descriptions and conversation content. Dropdowns submit immediately; Enter submits search, with a visible submit fallback without JavaScript. Click table headers to toggle ordering across the full result set, preserving filters and resetting pagination. Age and Awaiting response are separate sortable columns; missing owners/responses sort last. Priority starts in urgency order (Urgent to Low); customer sorting uses submitted priority only. Verified with 60 Django tests and Edge checks of all headers, both directions, filter retention, both roles and mobile layout.

Filter usability refinement: replaced the settings gear with a balanced six-tooth outline. The compact main row retains search, Component and Priority; native More filters expands Status and staff-only Company/Owner controls. An active count and Clear filters link make applied filtering visible; clearing preserves queue and sort. Advanced options use an explicit Apply filters button while the primary selects remain immediate. Verified with 61 passing tests and Edge keyboard, role, apply/clear, tablet and phone layout checks.

## Upload policies and navigation captions — 2026-09-29

Implemented admin upload defaults and staff per-case exceptions for allowed types, file size/count, submission size and case storage. Enforcement reuses the existing private upload and scan flow, with case locking, audit events and stale-form protection. Default limits preserve existing behavior; case overrides can be restored to defaults without removing files. Sidebar colours share the case/status palette, navigation descriptions appear on hover/focus, Settings options have captions, and the ticket-dialog new-tab action is styled as a button. Fixed a legacy two-column mobile navigation rule.

Verification: all 87 Django tests pass. Edge checks cover Admin, Staff and Customer permissions, captions, icon colours, invalid policy forms, 320/768/1440px layouts at the largest text setting, and the new-tab button. Live policy defaults and case overrides were not changed during browser verification.

## Attachments, editable ticket details and case panels — 2026-09-30

Added common document/image/archive/audio/video and diagnostic file groups, with decimal MB enforcement and file-size display. Existing default-format policies expand via migration 0016; explicit case overrides are retained. New formats are validated before the existing private scan flow, and scanner encryption/limit alerts fail closed. Unsupported browser preview formats show a download option.

New-ticket requester/company labels have pencil edit controls, retain edits on validation errors and remain separate from account ownership/company links. Upload pickers accept drag-and-drop and show request-transfer progress followed by scanning/saving status. AJAX success returns a destination without consuming feedback; failures preserve the current text/files for review. Both case panels use matching metadata spacing and disclosures; personal contact details are under More details, and assigned ownership is absent from the customer panel. Public message authors remain visible.

Verification: 91 Django tests passed; after a final MIME compatibility change, the 13 attachment/policy tests passed again. Edge passed 45 checks covering all roles, identity edits, dropped files, pending upload feedback, rich-text submission, failed-upload draft retention, ownership privacy and 320/390/768/1024/1440px layouts. Browser upload responses were controlled to avoid changing live cases; upload persistence and permissions were exercised against the test database. System and migration checks are clean.

## Inline case upload policies — 2026-09-30

Upload & Storage Policies now expands inside the case right panel like classification and internal priority. It reuses the existing policy form, with matching fields/buttons and a collapsible file-type list. Save and Restore return to the conversation; invalid or stale submissions preserve the draft in the expanded panel. Admin defaults retain their separate Settings page. Verified with 22 focused Django tests and browser checks for staff/admin/customer access, keyboard expansion, matching styles, retained validation drafts and 320–1440px modal layouts.

The case-panel policy action now opens a separate native dialog above the conversation. It has its own heading/Close control, responsive two-column fields, keyboard focus trapping and Escape dismissal. Closing/reopening preserves the policy draft; validation errors reopen the box automatically. The existing inline form remains available without JavaScript.

Verification for the separate box: 17 Edge checks passed across Staff/Admin/Customer, including keyboard opening, Escape/focus restoration without closing the parent case, draft retention, validation reopening, direct case pages and 320–1440px layouts. JavaScript syntax and patch checks pass.

## Claim action, response counts and refreshed examples — 2026-09-30

Claim case now matches the reference with a compact white outlined pill beneath Unassigned. A regression reproduced the response-count mismatch (My cases showed a total of 2 beside 1 case): summary metrics were calculated before queue/search filters. Metrics now aggregate the filtered queryset. Table and right panel reuse the same hours/minutes waiting label; closed/resolved cases cannot display a pending wait.

The local database and 13 private files were backed up in ignored `.local/backups/before-case-reset-20260930-102601.*` before replacing six old cases. That day's ten SAP B1 examples used the existing customer and two support staff; all four accounts and configuration remained intact. Their initial distribution was eight active, five awaiting response, two unassigned, two waiting and two completed. The October 2026 full demo reset later replaced those accounts, settings and cases; these counts are historical.

Verification: the count regression failed before the fix, then the full 94-test Django suite passed. The guarded reset test confirms accounts/configuration and workflow states. Edge passed 26 checks of sample data, queue/search count consistency, matching wait labels, customer privacy and the outlined button at 320–1440px. System/migration and patch checks pass.

## Stage 6 local pilot — 1 October 2026

Added shared portal/admin login throttling, strict HTTPS deployment settings, an isolated pilot with a restricted runtime database role, and encrypted matched database/private-file backup and restore tooling. Verification: 110 PostgreSQL tests, two recovery checks, 21 HTTPS browser checks, two end-to-end case lifecycles and a fresh actual-file restore passed. Independent review identified a missing-attachment backup gap, fixed and regression-tested. Two HSTS domain-policy warnings remain intentional. See [pilot evidence, operating steps and launch gates](stage6-local-pilot.md).

## Automatic ownership and organisation tables — 5 October 2026

The first public support/admin response claims an unassigned case within the existing locked transaction and records an internal claim event. Internal notes do not claim cases; replies preserve existing owners. A first reply can also propose a solution.

Customers can see table rows for cases linked to their organisation. Other requesters' rows have no detail link; detail, message, attachment and edit permissions remain requester-only. Shared search matches subjects/references, not private descriptions or conversations. Internal priorities remain private, and customer summary counts still describe their own cases. Organisation membership uses the company relationship, not editable company display text.

Verification: all 144 Django tests passed, including simultaneous reply ownership and organisation access boundaries. Existing desktop/tablet/mobile conversation browser checks passed. No database migration is required.
