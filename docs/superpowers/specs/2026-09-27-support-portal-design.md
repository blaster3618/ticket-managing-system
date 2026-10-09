# Support portal: proposed flow and design

> **Current implementation (9 October 2026):** This is the original design record. For implemented behavior, use the [case lifecycle](../../case-lifecycle.md), [data dictionary](../../data-dictionary.md), [email guide](../../stage7-email.md), and [implementation status](../../implementation-status.md). Category and Functional Module are independent, editable classifications. The Waiting sidebar groups Pending Support, Pending Customer, and Pending for third party. There are three roles: Admin, Staff, and Customer. Customer account creation requires username, company, and email; Django admin shows a generated initial password once and queues the same credentials for email when sending is configured. Admins can set a replacement password if email is unavailable. A customer may see other organisation tickets in the table but can open only their own. The dated proposals below are retained as design history where they differ from the current system.

**Historical 2026-09-29 amendment (superseded by the current implementation above):** Follow Variant A for the live portal; allow hiding/restoring the sidebar. Use Component as the single classification, with Admin/Staff add, modify and remove controls under Settings → Components Configuration. Removal retires choices and preserves existing records. User roles are exactly Admin (superuser), Staff and Customer. Historical category records remain read-only; CSV schema v2 removes categories.

Historical status as of 2026-09-28: Updated from user requirements. Variant A is selected for support and requester portals. At that time, stages 1–5 had been verified on PostgreSQL; launch protections and mail were pending. The throwaway UI prototype remains a design reference. Defaults explicitly labelled as proposals remain reviewable.

## Purpose and agreed scope

Make support requests traceable, reduce repeated email conversations, categorize issues, and make requests awaiting a response visible.

- Serve external customers and internal employees through a portal requiring sign-in.
- Both requesters and support staff can create tickets; staff can submit on someone else's behalf.
- One support team sees all cases. Staff claim ownership and can hand a case to another staff member.
- Ownership does not prevent other support staff from updating a case.
- Separate public replies from internal notes visible only to support staff.
- Use Variant A: sidebar navigation and a ticket table for both support staff and requesters, with no hero section and Coinbase styling.
- New tickets include Subject, Category, Component, structured Description, optional Issue date, requester-selected Priority, and Attachments; requester name, company, and submission date/time populate automatically.
- Store Scenario, Expected result, and Actual result separately and display them as three description tabs.
- Staff can configure component choices in Settings and optionally override priority internally without exposing that change to the requester.
- Store structured data that third-party reporting tools can analyse.
- Email integration is a later phase.

## Proposed defaults needing review

These are recommendations, not previously confirmed requirements:

- Admin-created accounts for the first release; no public registration. Username/password login, self-service password change, and administrator-assisted recovery after identity verification. Initial credentials use an existing secure channel and must be changed on first login.
- Requesters can see only their own tickets, including tickets staff created for them. An employee is a requester unless explicitly granted a support role.
- Only administrators manage accounts, companies, support access, and category choices. Support staff and administrators can manage component choices in Settings.
- Starter categories: Account/access, Technical issue, Billing/payment, General enquiry, Other. Staff correct categories during triage; administrators can rename or deactivate categories.
- Proposed priority labels: Low, Normal, High, Urgent. Requesters choose a priority; default the form to Normal. Preserve that choice separately from an optional private staff override.
- Statuses: New, In progress, Waiting for requester, Waiting for third party, Resolved, Closed.
- Staff can close a resolved case after confirmation; the requester can confirm and close it directly. No automatic closing or fixed response deadlines in the first release.
- Proposed attachment defaults: optional, up to five files, 10 MiB each, allowing PNG/JPEG/PDF/plain text. Other types and limits can be added when the actual support workflow requires them.

## Variant A and new ticket requirements

Variant A is the chosen layout for both roles: sidebar navigation, compact functional header, searchable ticket table, and case details. Keep the existing draft prototype as a reference; do not promote its browser-only role switching or data handling into production. The expanded New ticket form uses a full content page within the same shell so the description and attachments have enough space.

| Field | Entry | Storage and behaviour |
|---|---|---|
| Subject | Manual, required | `subject`, maximum 200 characters |
| Category | Requester selects, required | `category_id`; issue type such as Technical issue or Account/access |
| Component | Requester selects, required | `component_id`; affected product/module from active staff-configured choices; include a General / Not sure option |
| Description: Scenario | Manual, required | `scenario`; context and steps leading to the issue |
| Description: Expected result | Manual | `expected_result`; intended behaviour |
| Description: Actual result | Manual | `actual_result`; observed behaviour or error |
| Issue date | Manual, optional | `issue_date`, nullable date-only field; assumed to mean when the issue occurred, not a due date |
| Priority | Requester selects, required | `requester_priority`; proposed choices Low, Normal, High, Urgent |
| Attachments | Manual, optional | Separate Attachment rows and private file storage; never base64 in a description column |
| Requester name | Automatic, read-only | Authenticated requester profile plus `requester_name_at_submission` snapshot |
| Company | Automatic, read-only | Requester profile's `company_id` plus `company_name_at_submission` snapshot; an employee uses the employing organisation |
| Submission date and time | Automatic, read-only | Server-generated `created_at`, stored as a UTC timestamp and displayed in the user's timezone |

Proposed validation: subject and Scenario required; Expected result and Actual result can be blank for general enquiries. Each description section allows at most 10,000 characters. Explain each tab with a prompt, preserve all values when switching tabs or on validation failure, focus the tab containing an error, and implement keyboard-operable tabs. Do not add a fourth free-text Description field: the three sections together are the description. On small screens, keep the same accessible tabs and stack other fields.

The identity summary is visible above the form. The server derives identity and creation time rather than trusting posted read-only fields. For staff-created cases, select the requester first and populate that person's name/company; record the staff member separately as `created_by`. Administrators provision company data with accounts; if missing, block submission with a clear account-setup message and preserve the form. Later profile/company changes do not rewrite the submission snapshots. Same-company membership does not grant access to a colleague's tickets.

## Priority and component rules

- `requester_priority` is the submitted priority shown to the requester. Proposed default: it is fixed after submission; the requester can ask for a change in a public reply.
- `staff_priority_override` is nullable. Staff may set or clear it with an internal reason. `effective_priority` is the override when present, otherwise the requester priority. Both values are visible to staff with clear labels; only requester priority is exposed to customers.
- Queue sorting and staff priority filters use effective priority. Private changes must not appear in requester HTML, payloads, search, activity, exports, or future emails. Do not let an internal-only change reorder the requester's list or alter their public last-updated timestamp. Record the actor, old/new value, reason, and time in staff-only history.
- Component is separate from category: for example, Category = Technical issue, Component = Reporting. Initial module names are illustrative; seed General / Not sure and let staff configure real components.
- Settings allows support staff to add, rename, order, and deactivate components. Use stable IDs/codes, unique names ignoring case, and soft deactivation rather than deletion. Keep existing assignments and events when labels change. Customers can select only active components; a component deactivated while a form is open produces a field error without losing the draft.
- All support staff may correct a ticket's category/component; those classifications are requester-visible. Only priority overrides and their reasons are private. Audit configuration changes and prevent deactivation of the last active fallback choice.

## Attachments

Allow uploads with new tickets and messages. A file inherits the parent ticket/message visibility; an internal-note attachment is never accessible to requesters. Downloads require the same server-side authorisation as the parent, regardless of a guessed file ID. Keep files in private storage, use random storage keys, and preserve display filename, size, validated media type, uploader, timestamp, and scan status as metadata.

Validate count, total size (50 MiB), extension, and actual content; reject executable files, HTML, SVG, archives, mismatched types, and empty files under the proposed first-release allowlist. Scan uploads before making them downloadable; quarantined/failed scans are unavailable with a clear status. Serve accepted files as downloads with content-type sniffing disabled. Keep ticket data and upload failure states consistent; clean up abandoned staged files and let users retry without creating a duplicate ticket. Back up private file storage along with database metadata.

## Complete case flow

```mermaid
flowchart TD
    A[Sign in] --> B{Who submits?}
    B -->|Requester| C[Describe own issue]
    B -->|Support staff| D[Select requester and record issue]
    C --> E[Create ticket number and New case]
    D --> E
    E --> F[Shared queue: categorize and prioritize]
    F --> G[Staff claims case: In progress]
    G --> H[Investigate, public replies, internal notes]
    H --> I{Next action}
    I -->|Need requester information| J[Waiting for requester]
    J -->|Requester replies| H
    I -->|Need external help| K[Waiting for third party]
    K -->|Staff records outcome| H
    I -->|Handover| L[Reassign with internal handover note]
    L --> H
    I -->|Solution ready| M[Publish resolution: Resolved]
    M -->|Confirmed fixed| N[Closed]
    M -->|Still unresolved| O[Reopen with reason]
    N -->|Same issue returns| O
    O --> H
```

1. **Access:** administrator provisions customer, employee, or support access. A signed-in requester lands on My tickets; support lands on the shared queue.
2. **Submit:** collect the manual fields in the new ticket table, with Scenario / Expected result / Actual result tabs. Populate name/company from the requester account and submission time from the server. Staff selects an existing requester account; record both `requester` and `created_by`. If the person lacks an account or company, an administrator completes setup first. Public descriptions and initial attachments must contain only information suitable for the requester to see.
3. **Acknowledge:** generate a unique human-readable ticket reference, such as TKT-000123. Show the saved ticket immediately. The requester sees it in My tickets; staff sees it in the unassigned queue. No email is sent.
4. **Triage:** any support member can correct category/component and optionally set a private priority override. Show owner, status, effective priority, age, and whether a requester awaits a public response; retain the submitted priority for the requester.
5. **Claim:** an active support member claims an unassigned case. Set that staff member as owner and change New to In progress. Exactly one concurrent claim may succeed; the other user sees the current owner.
6. **Collaborate:** all support staff can add public replies, internal notes, and permitted metadata changes. Each entry records author and timestamp. Claiming is responsibility, not exclusive editing access.
7. **Wait:** Waiting for requester requires a public question. A requester reply returns that case to In progress if it has an owner, otherwise New. Waiting for third party requires an internal reason; the owner remains responsible for follow-up. A requester reply during third-party waiting flags a response needed without incorrectly removing that dependency.
8. **Handover:** the current owner or administrator selects another active support member and adds an internal handover note containing work done and next steps. Transfer ownership immediately; preserve status, ticket number, messages, and original timestamps. The recipient sees it in My cases. Other staff can continue helping without taking ownership.
9. **Resolve:** any support member can resolve an owned case after recording a public resolution summary. Store resolver and resolution time; retain the assigned owner. Internal notes alone cannot constitute a resolution.
10. **Complete:** the requester confirms the fix, or staff records confirmation on their behalf, and the case becomes Closed. Require a public closing explanation if staff closes it without direct requester confirmation. No deletion follows closure.
11. **Reopen:** a requester or staff member explicitly reopens a Resolved or Closed case with a public reason. Keep the same reference and history; return to In progress with its active owner or New/unassigned if that owner is inactive. A routine thank-you reply does not automatically reopen a case.
12. **Duplicate:** staff may close a duplicate with a reason and an internal link to the original. Preserve both histories; do not merge or delete records. A requester must never gain access to another person's ticket through the duplicate link.

## Access and visible information

| Capability | Requester | Support staff | Administrator |
|---|---|---|---|
| Create ticket for self | Yes | Yes | Yes |
| Create for another person | No | Yes | Yes |
| See all cases | No | Yes | Yes |
| Public reply | Own cases | All cases | All cases |
| Read/write internal notes | No | Yes | Yes |
| Set category/component/requester priority on submission | Own cases | On behalf of requester | Yes |
| Correct category/component after submission | No | Yes | Yes |
| Set/clear private priority override | No | Yes | Yes |
| Change status | Confirm/reopen own cases | Yes | Yes |
| Claim unassigned case | No | Yes | Yes |
| Transfer ownership | No | Owned cases | Any case |
| Manage accounts/companies/categories | No | No | Yes |
| Configure components in Settings | No | Yes | Yes |
| Download attachments | Own cases, public only | All cases | All cases |
| Export reporting data | No | With reporting permission | Yes |

The server enforces access on every request, including lists, searches, detail URLs, and form submissions. Requester views contain only public replies and public status events. Internal notes, ownership handovers, and duplicate references stay in the staff view. Disabled users cannot sign in; account deactivation retains historical authorship and releases their active cases back to the unassigned queue with an audit event.

## Screens

User direction: professional application UI with no hero section. Use compact functional headers, clear case metadata, and restrained Coinbase-inspired accents. Prioritize the queue and conversation over promotional copy or decorative panels.

UI direction confirmed on 2026-09-28: use the Coinbase reference installed in [DESIGN.md](../../../DESIGN.md) before writing any portal UI. Carry its white canvas, blue primary actions (#0052ff), soft-gray surfaces, pill buttons, rounded cards, and restrained typography into the login, queue, and conversation screens. Adapt its marketing-scale spacing to readable support workflows; use system sans-serif and monospace fallbacks when the referenced fonts are unavailable. Verify text contrast, visible focus, responsive layouts, and clearly labelled public/internal message audiences.

- **Login and password change.** Clear validation, keyboard access, password manager support.
- **My tickets.** Variant A ticket table: reference, subject, category/component, submitted priority, status, public updated time; search and status filter.
- **New ticket.** Variant A form page with automatic identity summary, manual fields, three description tabs, and attachment selection/status; requester selection available only to staff.
- **Support queue.** Variant A table: All active, Unassigned, My cases, Needs response, Waiting, and Completed views. Search by reference/subject; filter category, component, company, effective priority, status, and owner. Paginate results.
- **Case detail.** Summary and owner above the conversation; separate labelled Public reply and Internal note forms. Claim, Reassign, Wait, Resolve, Close, and Reopen actions shown when permitted. Staff sees the audit history.
- **Settings.** Support staff manage component choices here; configuration writes are audited.
- **Administration and reporting.** Built-in administration manages accounts, companies, roles, and categories; portal actions handle case edits. A permission-restricted reporting export provides structured CSV files.

## Traceability and response tracking

Persist each state/ownership/category/component/priority change with actor, time, and before/after values in the same database transaction as the change. Replies and audit entries are append-only through the portal; no hard-delete action is exposed for cases. Failed writes must not leave half a handover or an event without its change. Store public update time separately from internal update time so private triage activity does not leak through requester-facing timestamps.

Record creation time, first public staff response time, last public requester activity, last public staff activity, resolution events, and closure events. An internal note does not count as a public response. The creation of a staff-entered case does not itself count as a staff response. Reassignment does not reset response clocks.

Needs response means an active case has requester-visible input that has not received a later public staff response; initial descriptions count as input. Track the start of the unanswered period so repeated requester messages do not make an old case look new. A valid resolution or duplicate-closing message counts as a public response. Show elapsed calendar time and prioritize oldest unanswered cases; business-hour SLA rules are deferred.

## Technical proposal

Recommended: one Django application, PostgreSQL, server-rendered HTML, and plain CSS. Use Django authentication, forms, migrations, administration, and its test runner. This keeps the queue, permissions, and ticket writes together.

Two alternatives: a separate frontend/API offers more UI independence but adds interfaces and deployments; configuring an existing helpdesk may reduce development work but requires evaluating product fit and recurring cost. A single custom application is the proposed basis for this plan.

Use a supported Django LTS release with current security patches (5.2 LTS is the proposed line), Python 3.12, and a PostgreSQL version supported by that Django release. Exact dependency versions are selected and pinned when implementation starts.

Core records: Company, User (Django user plus company, requester type, and forced password-change flag), Category, Component, Ticket, Message (public/internal), Attachment, and TicketEvent. Ticket stores requester separately from creator and owner, the three description sections, issue date, both priority fields, identity snapshots, and public/internal update times. Keep shared workflow mutations in one module; views validate input and invoke it. Use database transactions, atomic claim updates, and a ticket version to detect stale metadata changes. Append-only comments from different staff must both survive.

## Data for external analysis

Use relational PostgreSQL tables with stable primary/foreign keys; keep status, category, component, company, priority, timestamps, and description sections in distinct typed columns. Do not store tickets as a single JSON document or comma-separated lists. Store dates as date-only values, instants in UTC, and durations as numeric seconds; distinguish blank values from zero. Event records include typed event/action, actor, visibility, before/after value, and timestamp so reassignment/reopen cycles can be analysed rather than overwritten.

First release: authorised staff with an explicit reporting permission can download UTF-8 CSV datasets for tickets, messages, events, attachments metadata, and lookup tables (companies, categories, components). Each file has a fixed one-row-per-record grain, documented column names, stable join keys, and ISO 8601 times. Export attachment metadata only, not file bytes or download secrets. Neutralise spreadsheet formula injection in user-entered text, quote multiline text, and preserve Unicode. Ticket CSV must contain one row per ticket regardless of how many messages/files it has. Supply a data dictionary, schema version, and sample queries for volume by company/component, requested versus effective priority, first response time, resolution time, and reopen counts. Define resolved/closed cases as distinct statuses in those metrics.

Exports containing staff priority overrides/internal material are staff-restricted, with download audits and the same permission checks as the reporting page. No requester reporting export or third-party connection is enabled by default. If a reporting tool later requires a live connection, provide a least-privilege read-only database role over curated views, not production write credentials. A data warehouse, streaming pipeline, and custom analytics engine are unnecessary for the first release.

## Stage 7: provider-neutral mail (updated 2 October 2026)

The user's revised scope is provider-neutral SMTP/IMAP over verified TLS, including password reset, automatic acknowledgements/public replies and incoming mail. New requests from unique verified Customers can create cases; unknown senders require staff review. See the [current plan](../plans/2026-10-02-stage7-email.md) and [email operations guide](../../stage7-email.md).

Connect one authorised support mailbox using environment-only credentials. Password/app-password and externally refreshed XOAUTH2 tokens are supported; automatic OAuth provisioning/renewal and API-only providers are deferred. Mail metadata stays separate from ticket reporting fields. A transactional outbox provides stable identifiers, retry/backoff and delivery status. Uncertain SMTP deliveries require confirmed admin retry. Only public text and protected portal links enter outgoing messages; internal notes, file bytes and private priority are excluded.

Correlate replies using stored message references, unique verified requester identity and trusted receiving-gateway authentication; never attach mail solely from a subject ticket number. Unknown senders/correlations require staff review. Suppress automatic loops and duplicates, use read-only IMAP polling, and apply existing attachment quarantine rules. Provider outage leaves the portal usable. Live mailbox acceptance remains required before enabling shared use.

Sources: [Django supported releases](https://www.djangoproject.com/download/), [authentication](https://docs.djangoproject.com/en/5.2/topics/auth/default/), [administration](https://docs.djangoproject.com/en/5.2/ref/contrib/admin/), [transactions](https://docs.djangoproject.com/en/5.2/topics/db/transactions/).

## Validation and launch criteria

- Walk one requester-created and one staff-created case from submission through claim, collaboration, handover, waiting, resolution, closure, and reopening.
- Prove that another requester cannot discover a case or internal note, including by guessing URLs or changing form fields.
- Prove two simultaneous claims cannot replace each other and stale edits cannot silently erase a colleague's change.
- Prove waiting age and first response do not reset on notes, repeat requester messages, or transfers.
- Validate required fields server-side, escape user content, protect writes against CSRF, and rate-limit login attempts before public launch.
- Test keyboard navigation, readable errors, mobile layouts, and public/internal composer labels.
- Verify Variant A for both roles; all three description tabs retain data, automatic identity cannot be forged, optional issue date does not replace creation time, and missing company data has a clear recovery path.
- Verify requester priority stays unchanged after setting/clearing a private override, including client payloads, public timestamps, exports, and later email templates.
- Verify staff component configuration, renamed/inactive choices, and stale forms; old assignments remain analysable.
- Verify upload limits/content, quarantine, private downloads, internal-note attachment isolation, failure cleanup, and database-plus-file backup restoration.
- Import sample exports into an external spreadsheet/BI tool; verify joins, row counts, Unicode, multiline text, formula protection, and response-duration calculations.
- Deploy a pilot using HTTPS, production settings, separate administrator credentials, restricted database access, and scheduled backups. Successfully restore a backup in an isolated environment before opening access to real requesters.

Live mailbox acceptance, automated routing, business-hour SLAs, knowledge base, AI assistance, and advanced analytics remain later work. Structured reporting exports and attachments are included in the first release.
