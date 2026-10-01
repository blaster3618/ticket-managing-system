# Support Portal Implementation Plan

**2026-09-29 amendment (supersedes older classification/role wording below):** Follow Variant A for the live portal; allow hiding/restoring the sidebar. Use Component as the single classification, with Admin/Staff add, modify and remove controls under Settings → Components Configuration. Removal retires choices and preserves existing records. User roles are exactly Admin (superuser), Staff and Customer. Historical category records remain read-only; CSV schema v2 removes categories.

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development or executing-plans to implement this plan stage-by-stage. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a signed-in support portal where customers and employees can track cases and one support team can claim, collaborate, hand over, and complete them.

**Architecture:** One Django application backed by PostgreSQL, with server-rendered pages. Centralize ticket permissions and transactional workflow changes; reuse built-in authentication and administration.

**Tech Stack:** Python 3.12, patched Django 5.2 LTS, PostgreSQL, HTML, CSS, Django's built-in test runner. Select compatible production server and login throttling support during the foundation task, reusing deployment-platform features where available.

**Spec:** [Proposed flow and design](../specs/2026-09-27-support-portal-design.md).

**Status:** Updated on 2026-09-28 with the user's selected Variant A and expanded ticket, priority, component, reporting, and later-mail requirements. Stages 1–5 are implemented and verified on PostgreSQL; stages 6–7 remain unimplemented. A throwaway prototype remains as a design reference. Proposed defaults in the spec remain reviewable.

## Seven-stage delivery order

1. Accounts and company profiles; Variant A shell for both roles.
2. Structured ticket creation and staff component Settings.
3. Ownership, internal priority overrides, and handover.
4. Public/private conversations, secure attachments, and full case lifecycle.
5. Queue filtering, response tracking, structured reporting exports, and data dictionary.
6. Security, usability, recovery, and pilot release.
7. Google and Outlook email integration, after the portal release (low priority).

Complete stages 1–6 for the first portal release. Stage 7 is a separate, later delivery; finish each stage's verification before progressing.

## Global constraints

- Professional application UI with no hero section; use compact functional headers and restrained Coinbase-inspired accents.
- Variant A is selected for both support and requester portals: sidebar navigation and a ticket table. Use a full content page for the expanded New ticket form.
- New ticket manual fields: Subject, Category, Component, Description tabs (Scenario, Expected result, Actual result), optional Issue date, Priority, and Attachments.
- Populate requester name/company from the selected account and submission date/time from the server; retain identity snapshots.
- Keep requester priority separate from an optional staff-only override. Private triage changes must not appear in customer data or public activity timestamps.
- Support staff can configure component choices in Settings. Store distinct, typed fields and stable relationships for third-party analysis.

- Serve external customers and internal employees through a portal requiring sign-in.
- Both requesters and support staff can create tickets; staff can submit on someone else's behalf.
- One support team sees all cases. Staff claim ownership and can hand a case to another staff member.
- Ownership does not prevent other support staff from updating a case.
- Separate public replies from internal notes visible only to support staff.
- Google and Outlook email auto-acknowledgements, outgoing public replies, and incoming replies are a low-priority later phase.
- Read the user-selected [Coinbase design reference](../../../DESIGN.md) before all UI work. Apply its white and soft-gray surfaces, blue primary actions, pill buttons, rounded cards, and restrained typography to portal screens, with accessible contrast and system-font fallbacks.
- Treat every proposed default in the spec as a reviewable assumption.

## Review focus

1. Direct URL and forged form access must not reveal another requester's case or internal material: stages 2 and 4.
2. Two staff claiming/editing simultaneously must not silently overwrite ownership or metadata: stage 3.
3. A staff-created ticket must belong to the selected requester and must not fabricate a first response: stages 2 and 5.
4. Deactivated owners and handovers must preserve accountability and ticket history: stages 3 and 4.
5. Repeated requester messages, internal notes, transfers, and reopening must not hide an unanswered request: stages 4 and 5.

Additional acceptance checks: forged automatic identity/company/time and stale component choices (stage 2); staff priority leakage (stages 3, 5, and 7); tab validation/draft retention and upload failures (stages 2 and 4); export row duplication, formula injection, and incorrect durations (stage 5).

## Planned file responsibilities

Paths below are proposed files to create, not files currently present.

| Files | Responsibility |
|---|---|
| `manage.py`, `config/settings.py`, `config/urls.py`, `config/wsgi.py`, `requirements.txt`, `.env.example`, `.gitignore` | Application entry point, runtime, dependencies, safe configuration |
| `accounts/models.py`, `accounts/admin.py`, `accounts/middleware.py`, `accounts/tests.py`, `accounts/migrations/` | Company/profile records, user type, forced password change, account lifecycle, account administration |
| `tickets/models.py`, `tickets/migrations/`, `tickets/admin.py` | Structured ticket, component, attachment, message, event, and category schema |
| `tickets/permissions.py`, `tickets/workflow.py` | Scoped visibility, role checks, transactional case actions |
| `tickets/forms.py`, `tickets/views.py`, `tickets/urls.py` | Validated portal requests and page data |
| `tickets/attachments.py` | Upload validation, quarantine/scanning, and authorised download handling |
| `tickets/reporting.py`, `docs/data-dictionary.md` | Permission-restricted CSV exports, dataset grain, join keys, and metric definitions |
| `tickets/tests.py` | Small integrated regression suite for access and ticket lifecycle |
| `templates/base.html`, `templates/registration/`, `templates/tickets/`, `static/portal.css`, `static/ticket-form.js` | Variant A pages, description tabs, component Settings, upload UI, responsive styling |
| `README.md`, `docs/operations.md` | Setup, verification, deployment, backup and recovery instructions |

Standard Django application registration files are generated with their owning application; no independent API or frontend project is needed.

## Shared implementation boundaries

- Use Django's User model contract through a small custom `AbstractUser` subclass created before the first migration. Add `requester_type` (customer/employee), `company` foreign key, and `must_change_password`; use a Support group for support access and superuser status for administrators. Company stores a stable ID and name; company membership does not expand case visibility.
- `visible_tickets(user)` in `tickets/permissions.py` returns all tickets for support/admin and only `requester=user` for other authenticated users. Anonymous access is denied by the views.
- `visible_messages(user, ticket)` applies case access first, then removes internal messages for requesters. Searches and counts use the same visibility scope.
- `create_ticket(actor, requester, subject, category, component, scenario, expected_result, actual_result, issue_date, requester_priority)` returns a saved ticket. Validate the selected active choices and permission to nominate a requester; derive identity snapshots and `created_at` server-side. Attachment uploads attach to this saved ticket using stage 4's explicit pending/failed states.
- `claim_ticket(actor, ticket_id)` atomically claims an unassigned active ticket.
- `update_ticket(actor, ticket_id, expected_version, category, component)` applies public classification changes and rejects stale metadata edits.
- `set_priority_override(actor, ticket_id, expected_version, priority_or_none, reason)` allows only support/admin to set or clear the private override. Keep `requester_priority` and `public_updated_at` unchanged; audit the reason internally.
- `effective_priority(ticket)` returns `staff_priority_override` when present, otherwise `requester_priority`. Requester views use the submitted field directly and never serialize the override.
- `save_component(actor, component_id_or_none, name, sort_order, active)` validates staff permissions and active fallback availability, and audits creation/configuration changes.
- `upload_attachment(actor, ticket_id, message_id_or_none, uploaded_file)` validates file and parent permissions, records a quarantined attachment, and returns its metadata. `download_attachment(actor, attachment_id)` serves only scan-approved files whose parent the actor may read.
- `export_dataset(actor, dataset_name, filters)` validates reporting permission and returns a streaming CSV response with documented columns and a download audit event.
- `add_message(actor, ticket_id, body, visibility)` appends a message without replacing concurrent messages; requesters may submit only public messages.
- `reassign_ticket(actor, ticket_id, expected_version, new_owner, note)` validates the current owner/admin, active recipient, and nonempty handover note.
- `transition_ticket(actor, ticket_id, expected_version, target_status, reason)` validates actor, source/target state, and the required public/internal reason described in the spec.
- Workflow actions raise Django `PermissionDenied` for disallowed actors and `ValidationError` for invalid state, inactive target, or stale form. Views preserve submitted text and return a readable error; they do not retry stale changes automatically.

## Stage 1: Accounts and signed-in portal shell

**Files:** runtime/configuration files, `accounts/`, base and registration templates, `static/portal.css`, `README.md`.

**Deliverable:** an administrator can provision requester and support accounts; each signs in to the appropriate empty landing page.

- [x] Create the Django project and custom user before initial migrations; configure PostgreSQL and environment-based secrets. Pin supported dependency versions after checking compatibility.
- [x] Read `DESIGN.md` and implement the selected Variant A sidebar/table shell for both roles. Map colors, spacing, and radii to `static/portal.css`; keep public/internal audience labels explicit and verify contrast and keyboard focus. Do not ship the prototype role/layout switcher.
- [x] Add Company and the requester-company relationship before creating sample users. Provision customer companies and the internal employer through account administration; require display name/company before ticket submission. Preserve account IDs on later name/company changes.
- [x] Add account checks for anonymous redirects, valid login, disabled-user rejection, enforced initial password change, and requester denial of administration/support access.
- [x] Run those checks and confirm the missing account behavior fails before implementing it.
- [x] Wire Django login/logout/password-change views and administrator-managed groups. Ordinary staff cannot grant support access. Document provisioning and administrator-assisted recovery.
- [x] Run `python manage.py test accounts` and `python manage.py check`; manually sign in as each role. Commit the completed account slice.

## Stage 2: Create and read traceable tickets

**Files:** ticket models/migrations, permissions, forms, views, URLs, list/create/detail/settings templates, `static/ticket-form.js`, `tickets/tests.py`, category admin.

**Deliverable:** a requester creates a ticket and sees its history; staff can create one for an existing requester.

- [x] Write checks for subject/Scenario/category/component/priority requirements, text length limits, nullable issue date, unique reference, correct requester versus creator, missing company, requester-scoped lists/detail/search, and forged requester/name/company/creation-time input.
- [x] Confirm these checks fail, then create Category, Component, Ticket, Message, and TicketEvent. Use stable foreign keys and a database-generated ticket ID formatted as TKT-000123. Store `subject`, `scenario`, `expected_result`, `actual_result`, `issue_date`, `requester_priority`, nullable `staff_priority_override`, identity snapshots, and separate public/internal update times as distinct columns.
- [x] Implement `visible_tickets`, `visible_messages`, and the expanded `create_ticket`; initialize unassigned/New with the requester's selected priority and no override. Record creation atomically; do not expose unrestricted ticket editing through admin.
- [x] Build the Variant A New ticket page with automatic read-only identity summary, native optional date input, priority select, and three description tabs. Keep Expected result/Actual result optional for general enquiries, as proposed in the spec. Preserve drafts across tab changes/errors; select and focus the first invalid tab. Before client JavaScript initializes, show all description fields so submission still works.
- [x] Add staff-only component Settings: add, rename, reorder, deactivate; seed General / Not sure. Test denial for requesters, case-insensitive duplicate names, last-fallback protection, historical assignments after rename/deactivation, and stale form selection errors. Keep account/role management administrator-only.
- [x] Add paginated My tickets/shared queue pages. A staff-created ticket uses the selected requester's identity/company, retains staff creator, and does not fabricate a first public response. Category remains issue type; Component remains affected product/module.
- [x] Run `python manage.py test accounts tickets`; use two requester accounts to verify cross-account access is denied. Commit the ticket creation slice.

## Stage 3: Claim, triage, collaborative edits, and handover

**Files:** `tickets/workflow.py`, forms/views/detail template/tests; account deactivation handling in `accounts/admin.py`.

**Deliverable:** staff can claim, categorize, prioritize, and transfer cases while teammates can still help.

- [x] Add checks for two concurrent claims, stale metadata edits, unauthorized transfer, inactive recipient, blank handover note, and deactivation of an owner with active cases. Use Django `TransactionTestCase` on PostgreSQL for concurrency behavior.
- [x] Confirm the tests expose missing behavior, then implement atomic claim, version-checked updates, and owner/admin transfer with an audit event in the same transaction. Failed actions leave neither partial state nor misleading events.
- [x] Allow all support staff to update category/component and set/clear private priority overrides with a reason. Only the owner/admin transfers an already owned case. A handover preserves status, reference, and response timing.
- [x] Test requester priority=High, override=Normal: staff sees both values and sorts on Normal, customer still sees High. Clear the override and confirm effective priority returns to High. Assert private reasons/values are absent from requester HTML/payloads/search/activity, and that `public_updated_at` remains unchanged after internal override changes.
- [x] On account deactivation, release active cases to the shared unassigned queue, retain waiting states, and record the reason/previous owner. Keep historical ticket authors and completed-case ownership records.
- [x] Run `python manage.py test accounts tickets`; demonstrate staff B updating a case owned by staff A, then A handing it to B. Commit the ownership slice.

## Stage 4: Conversations, attachments, and complete case lifecycle

### Public conversation, private collaboration, and attachments

**Files:** ticket workflow/forms/views/detail template/tests, `tickets/attachments.py`, attachment models/migrations, private storage configuration.

**Deliverable:** both sides can converse, and staff can collaborate privately without losing concurrent comments.

- [x] Add checks for requester denial of internal-message posting, absence of internal text from requester HTML/search/counts, escaped malicious HTML, required body text, and simultaneous append-only messages.
- [x] Confirm failure, then implement `add_message` with explicit public/internal validation and server-enforced author identity. Store messages as append-only records through the portal.
- [x] Display separate Public reply and Internal note composers to staff. Show a clear audience label beside each action. Requesters have only the public composer.
- [x] Store public response timestamps only for public staff replies; preserve the oldest unanswered requester time across repeated requester messages. Replies on waiting cases follow the spec's state rules.
- [x] Add Attachment metadata with ticket, optional parent message, random private storage key, original filename, content type, size, uploader, timestamp, and scan status. Initial-ticket uploads are public to the requester/support; message uploads inherit the message audience. Do not expose storage URLs or inline raw file content.
- [x] Add native multi-file selection, selected filenames/sizes, removal before submission, and per-file pending/success/failure status. Enforce the proposed five-file/10 MiB each/50 MiB total limit server-side, allowed PNG/JPEG/PDF/plain-text types, file signature/content checks, and scan-before-download. Integrate a maintained scanner and fail closed if it is unavailable.
- [x] Test allowed files, forged MIME/type mismatch, empty/oversized files, executable/HTML/SVG/archive rejection, failed scans, guessed download IDs, cross-requester access, and internal-note attachment access. Authorised downloads use attachment disposition and disable content-type sniffing.
- [x] Make upload retries target the existing ticket rather than creating another one; show a saved-ticket reference even if a later upload fails. Remove abandoned staged objects and test partial-storage/database failures. Document which upload state is retriable and verify no downloadable orphan remains.
- [x] Run `python manage.py test tickets`; manually inspect the same case as staff and requester, including direct URLs. Commit the conversation slice.

### Waiting, resolution, closure, duplicates, and reopening

**Files:** ticket workflow/forms/views/detail template/tests; ticket models/migrations only for any state fields not already included.

**Deliverable:** the complete lifecycle works without losing case history or leaking linked cases.

- [x] Add checks for requester reply while waiting, third-party waiting, resolution without a public summary, closure without confirmation/explanation, thank-you replies after resolution, reopen with inactive owner, and inaccessible duplicate originals.
- [x] Confirm failure, then implement `transition_ticket`: staff controls operational statuses; the requester may confirm closure or explicitly reopen only their own ticket. Require the reason audience and prerequisites defined by the spec.
- [x] Resolve only assigned cases with a public summary. Staff may explicitly move an active case back to In progress after a dependency clears; returning a case to New clears ownership and records it. Ownership and status changes remain atomic.
- [x] Add close-as-duplicate with a staff-only original reference and public explanation. Preserve both cases; prevent self-linking. Never expose the original's identity/content to an unauthorized requester.
- [x] Run `python manage.py test accounts tickets`; walk a full case through both waiting branches, handover, resolve, close, and reopen. Commit the lifecycle slice.

## Stage 5: Queue visibility, response tracking, and reporting

### Queue visibility and response tracking

**Files:** ticket views, list/detail templates, tests, indexes through migrations if required by actual queries.

**Deliverable:** staff can immediately find unassigned cases, their own work, and the oldest unanswered requests.

- [x] Add checks for filters scoped to the user's visibility, Needs response after initial submission, notes and transfers preserving wait time, repeated messages preserving unanswered-period start, and explicit reopening beginning a new unanswered period.
- [x] Confirm failure, then add All active, Unassigned, My cases, Needs response, Waiting, and Completed views with shared filters and pagination.
- [x] Use Variant A tables. Add company/component filters for staff and display/filter effective priority there; requester pages display only submitted priority and public update time. Test company peers cannot see one another's cases, and private priority changes do not alter requester filters or ordering.
- [x] Display ticket age and elapsed time awaiting public response. Use UTC storage and local display; label elapsed calendar hours. Do not imply agreed SLA targets or count an internal note as a response.
- [x] Show creation, first public response, resolution, and closure timestamps in staff history. Completed cases remain searchable; completion events do not erase earlier resolution/reopen cycles.
- [x] Run `python manage.py test tickets`; verify the queue with sample cases across all states. Commit the queue slice.

### Structured reporting exports

**Files:** `tickets/reporting.py`, reporting view/URL/template, `tickets/tests.py`, `docs/data-dictionary.md`, `docs/operations.md`.

**Deliverable:** authorised staff can import consistent ticket data into third-party spreadsheet/BI tools without hand-parsing descriptions.

- [x] Define stable CSV schemas for tickets (one row per ticket), messages (one per message), events (one per event), attachment metadata (one per file), and company/category/component lookup tables. Include schema version and stable join IDs; exclude password/token fields and private file storage keys.
- [x] Document each field's meaning, type, nullability, visibility, and join target. Include Scenario/Expected result/Actual result separately, issue date separately from created-at, identity snapshots, both priority fields in staff-only datasets, and public/internal timestamp meanings. Store timestamps in UTC; export ISO 8601 and numeric duration seconds.
- [x] Add checks for reporting permission, duplicate ticket rows after joining messages/files, null dates, Unicode/multiline descriptions, commas/quotes, and spreadsheet formula prefixes. Test a fixture with one ticket, three messages, and two files yields one ticket row, three message rows, and two attachment rows.
- [x] Implement `export_dataset` with Django streaming responses and Python's CSV library, fixed allowlisted columns, safe quoting/formula neutralisation, and auditable downloads. Apply ticket filters once, and scope child datasets to the same selected tickets; retain referential consistency across datasets. Exports are support/admin-only with explicit reporting permission.
- [x] Add sample SQL queries to the dictionary for tickets by company/component, priority overrides, first response seconds, latest resolution duration, and reopen counts. Define first response as first public staff response minus creation, latest resolution duration as latest resolution time minus creation including waits, and reopen count from explicit events. Unresolved/missing response durations remain null.
- [x] Run `python manage.py test tickets`; import the sample export in an available spreadsheet/BI tool and verify counts, joins, and duration values. Document a future read-only curated-view connection option without creating external credentials or a data pipeline now.

## Stage 6: Security, usability, and pilot release

**Files:** settings/dependencies as needed, account/ticket tests, templates/CSS, `README.md`, `docs/operations.md`.

**Deliverable:** a small group can use the portal with verified access controls and recoverable data.

- [x] Run the full integrated suite and add only missing regression checks for the agreed flow. Check unauthorized POSTs, CSRF, disabled accounts, database write failure, and attempts to change message audience through a forged form.
- [x] Configure HTTPS, secure session cookies, allowed hosts, `DEBUG=False`, secrets outside source control, database access restrictions, and login throttling. Reuse host-level throttling if available; otherwise choose maintained Django-compatible support. Prove repeated failed logins are limited.
- [x] Verify Variant A for both roles, keyboard-operable description tabs, error focus/retained input, automatic name/company/time, optional issue date, mobile ticket tables/forms, attachment failure recovery, and public/internal audience labels.
- [x] Run `python manage.py test` against PostgreSQL and `python manage.py check --deploy` against production settings. Resolve relevant warnings before launch.
- [ ] Provision the selected host and database, apply migrations, create administrator credentials securely, and configure daily encrypted backups with a proposed 30-day retention. This implies a proposed recovery point of up to 24 hours; review against business needs before launch.
- [x] Restore database and private file storage backups into an isolated environment; verify cases, messages, accounts/companies, components, priority history, audit events, and actual attachment downloads. Document restore and rollback steps; take a backup before migrations.
- [ ] Pilot with support staff plus one employee and one customer account. Complete one case end to end, collect issues, fix launch blockers, and open access after the pilot passes. Commit the release documentation.

Local pilot decision (1 October 2026): engineering checks above passed in an isolated local HTTPS deployment; see [evidence and gates](../../stage6-local-pilot.md). Human acceptance and hosting-dependent daily off-machine backups remain open. Employee testing uses Customer permissions. The two HSTS subdomain/preload warnings remain intentional until a public domain is selected.

## Stage 7: Google and Outlook email integration — later, low priority

**Files when this phase starts:** `mail_integration/models.py`, `mail_integration/google.py`, `mail_integration/outlook.py`, `mail_integration/views.py`, `mail_integration/tasks.py`, `mail_integration/tests.py`, provider settings UI, and operations documentation. Do not scaffold these during the portal release.

**Deliverable:** automatic ticket acknowledgements, public replies sent from the support mailbox, and requester email replies appended to existing cases, for both providers.

- [ ] Confirm the actual Google/Microsoft mailbox types and tenant ownership; verify current official Gmail API and Microsoft Graph mail documentation and minimum OAuth permissions. Register the integrations with the mailbox administrator, encrypt tokens, and support disconnect/revocation. Do not invent scopes or assume consumer/business tenants have identical setup.
- [ ] Add connection/provider identifiers, message/thread mappings, inbound deduplication keys, and an outbound delivery record with pending/sent/failed state. Preserve stable ticket references, source, and author identity; keep mail metadata separate from reporting fields.
- [ ] Build outbound acknowledgement/public-reply delivery using an outbox and idempotency keys. Retry transient failures with backoff; show failed delivery to staff. Exclude internal notes, internal attachments, and private priority overrides/reasons from every outgoing template and payload.
- [ ] Match inbound replies using stored conversation/message references and validate sender against the case requester. Route unknown senders or unmatched threads to staff review; a ticket number in the subject alone is insufficient. Append authorised replies through the same workflow as the portal.
- [ ] Handle duplicate/out-of-order events, token expiry/revocation, subscription renewal, bounces, auto-responder loops, and attachments using stage 4's checks. Do not send an automatic acknowledgement for every incoming automatic reply.
- [ ] Test each provider using controlled test mailboxes: create ticket → receive acknowledgement → staff replies → requester replies by email → reply appears once in the right case. Test provider outages, duplicate delivery, wrong sender, private-priority leakage, and internal-note exclusion. Portal operations must continue when email is unavailable.

Incoming email creating a brand-new ticket, shared-mailbox variants not selected for the pilot, and advanced mail automation require separate scope decisions; they do not block the portal launch.

## Definition of done

A signed-in customer or employee uses Variant A to submit the expanded form, with automatic identity/time, structured description tabs, component, selected priority, optional issue date, and attachments. They can follow, reply to, confirm, and reopen their case. Support can configure components, submit on behalf, triage with private priority overrides, claim, collaborate, hand over, wait, resolve, and close. Each action remains traceable; requester-facing data never exposes another person's case, internal notes/files, or private priority changes. Authorised reporting exports preserve typed fields, stable relationships, and documented metrics. The pilot runs with tested database/file recovery and production protections. Google/Outlook mail is independently accepted after the portal release.

The Django application now implements stages 1–5; the throwaway prototype is unchanged. Production launch still requires stage 6. Proposed defaults to review are the issue-date meaning, description-field requirements, priority labels, attachment types/limits, company provisioning, completion rules, and response targets. Host and mailbox selection are deployment decisions; low-priority email work does not block the portal.
