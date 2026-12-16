# Reporting data dictionary (schema v7)

[Project home](../README.md) · [Case lifecycle](case-lifecycle.md) · [Developer guide](developer.md)

A **Group** is the customer organisation. Its **Companies** include one active parent and any subsidiaries. In the database and schema-v7 CSV files, `company`, `company_id`, `company_name_at_submission` and the `companies` dataset refer to groups. The fields `entity`, `entity_id` and `entity_name_at_submission` refer to companies. Business groups are separate from authentication role groups.

## Classification

Category and Functional Module are independent. New portal tickets require both; older unclassified cases retain null category IDs. `category_id` joins the `categories` export (`id`, `name`, `active`). The stable `component_id` and `components` export names refer to Functional Modules. Staff can add, rename, and permanently delete categories and modules in Settings without deleting case history.

Starting module choices follow [SAP Business One Main Menu modules](https://help.sap.com/doc/saphelpiis_hc_b1_image_repository_consultant_training_basic_b1_90_tb1000_01_02_pdf/9.0/en-US/B1_90_TB1000_01_02.pdf) and are editable for your installation.

All datasets require an active Support/admin account plus `tickets.export_reports`. Administrator status grants this permission through Django. These exports contain internal information and must not be shared with requesters. No passwords, tokens, file bytes or private storage keys are exported.

Schema v7 adds `entity_id` and `entity_name_at_submission` to the tickets export. All datasets now report version 7; other columns are unchanged. Update downstream imports that enforce the previous column list or version 6.

Schema v6 removed the deprecated `reopen_count` column from the tickets export. Imports upgrading from version 5 must also account for that removal.

## Import and relationships

CSV is UTF-8 with BOM, all cells quoted, comma delimited and CRLF record terminators. Embedded newlines and quotes are retained. `schema_version` is `7` in every row. Empty cells represent null/absent optional values. Booleans are `true`/`false`. Dates use YYYY-MM-DD; timestamps use ISO 8601 UTC with `+00:00`; durations are numeric calendar seconds. Preserve IDs as integers/text, never floating-point scientific notation.

Leading `=`, `+`, `-`, `@` (including after whitespace), or a leading tab/newline/carriage return is neutralized by prefixing an apostrophe. This applies only to text cells. Do not strip that protection before opening exports in a spreadsheet.

| Dataset | Grain | Relationships |
|---|---|---|
| tickets | One row per ticket | company_id → companies.id; category_id → categories.id; component_id → components.id |
| messages | One row per message | ticket_id → tickets.id |
| events | One row per ticket event | ticket_id → tickets.id |
| attachments | One row per file attempt, including failed/rejected | ticket_id → tickets.id; nullable message_id → messages.id |
| companies | One row per selected group | Stable group ID; labels may change |
| categories | One row per selected category | Stable category id; labels may change |
| components | One row per selected component | Stable component id; labels may change |

Apply the same queue filters when downloading related datasets. Ticket IDs are materialized once per download; each child export is restricted to that selection and lookup exports include only referenced records. Each HTTP download is independent: concurrent edits between downloads may change selection or rows. For a point-in-time analysis, export during a quiet period or use a future read-only snapshot connection. `duplicate_of_id` can refer outside the current selection; export all cases if you need the original row. User IDs reference provisioned accounts; no user credential dataset is exported.

Each ticket has a group and a company within that group, including cases for the parent itself. There is no separate company lookup export. Use `entity_id` for the link and `entity_name_at_submission` for the submitted name. Older cases without a company link now reference their group's parent. The migration leaves the original labels intact. When the submitted company name is empty, use `company_name_at_submission` for display.

Customers can select active companies in their assigned group. Support staff can select any active group when submitting on behalf of a customer. A group assignment allows summary access but does not grant access to another customer's conversation. Choosing a group for a case leaves the requester's profile unchanged.

## Metrics

- First response seconds = first public staff reply minus created_at. Staff entering the initial ticket, internal notes and handovers do not count. Null until a public response exists; retained through reopen cycles.
- Latest resolution seconds = latest resolved_at minus created_at, including waits, only while currently Solution proposed, Closed or Closed without response. Null for active/unresolved cases or cases closed only as duplicates without a proposed solution.
- unanswered_since = start of the current **Awaiting support** period. Initial submission starts it. Every public support reply must choose one of two actions: **Request customer response** (moves the case to Awaiting customer) or **Propose a solution** (moves it to Solution proposed); either action clears the pending-support clock. Internal notes do not change it. A customer reply or **Issue not resolved** feedback starts a new Awaiting support period. Completed cases have no pending response clock. Elapsed hours are calendar time, not a business-hours SLA.
- resolved_at/closed_at preserve the most recent historical times even when a case is reopened. Events retain every cycle; use status together with historical timestamps.
- Public/internal updated times are separate. Private priority changes, internal notes and handover do not change the public timestamp. Public status changes do.

## Field definitions

### tickets

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 7. |
| id | integer | No | Stable primary key for this dataset. |
| reference | text | No | Human-readable TKT ticket reference. |
| requester_id | integer | No | Account that owns the request. |
| created_by_id | integer | No | Account that entered the initial case; may be staff acting on behalf. |
| company_id | integer | No | Protected group reference. The group name at submission is stored separately. |
| requester_name_at_submission | text | No | Requester display-name snapshot. |
| company_name_at_submission | text | No | Group-name snapshot. |
| entity_id | integer | No | Protected company reference within the recorded group, including the parent company. |
| entity_name_at_submission | text | Yes | Submitted company name, retained after renames. May be blank on older cases linked to the parent during migration. |
| subject | text | No | Short issue summary. |
| category_id | integer | Yes | Independent category lookup; blank on older unclassified cases. |
| component_id | integer | Yes | Functional Module lookup; null when the choice is deleted. |
| category_label | text | No | Current category name, or its preserved name after deletion. |
| component_label | text | No | Current module name, or its preserved name after deletion. |
| scenario | text | No | Context and reproduction steps. |
| expected_result | text | Yes | Intended behavior; optional. |
| actual_result | text | Yes | Observed behavior/error; optional. |
| issue_date | date | Yes | Requester-supplied occurrence date, not submission timestamp or due date. |
| requester_priority | text | No | Original submitted low/normal/high/urgent value. |
| staff_priority_override | text | Yes | Optional private priority correction. |
| effective_priority | text | No | Override when present; otherwise submitted priority. |
| status | text | No | `pending_support` (Awaiting support), `pending_customer` (Awaiting customer), `waiting_third_party` (Awaiting third party), `solution_given` (Solution proposed), `closed` (Closed) or `closed_without_response` (Closed without response). |
| archived_at | UTC timestamp | Yes | Staff archive time; null for active cases. Archived cases retain their status, ownership, conversation and files, and are excluded from normal queues and exports unless the archived queue is selected. |
| owner_id | integer | Yes | Current assigned staff account; nullable if unassigned. |
| created_at | UTC timestamp | No | Server-generated record creation time. |
| public_updated_at | UTC timestamp | No | Most recent public case activity. |
| internal_updated_at | UTC timestamp | No | Most recent case workflow or message activity, including private changes. |
| first_response_at | UTC timestamp | Yes | First public staff reply. |
| last_requester_activity_at | UTC timestamp | Yes | Most recent public requester message. Initial input is represented by created_at. |
| last_staff_response_at | UTC timestamp | Yes | Most recent public staff message. |
| unanswered_since | UTC timestamp | Yes | Start of the current Awaiting support period; null in other statuses. |
| resolved_at | UTC timestamp | Yes | Most recent historical resolution time. |
| closed_at | UTC timestamp | Yes | Most recent historical closure time. |
| resolved_by_id | integer | Yes | Staff account that most recently resolved the case. |
| duplicate_of_id | integer | Yes | Original ticket, staff-only reference; may lie outside the filtered selection. |
| first_response_seconds | decimal seconds | Yes | Numeric calendar seconds from creation to first public response. |
| latest_resolution_seconds | decimal seconds | Yes | Numeric seconds to latest proposed solution; null in pending states or when no solution was proposed. |

### messages

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 7. |
| id | integer | No | Stable primary key for this dataset. |
| ticket_id | integer | No | Parent ticket join key. |
| author_id | integer | No | Message author account. |
| body | text | No | Plain-text message, including internal notes in these staff datasets. |
| visibility | text | No | public or internal audience. |
| created_at | UTC timestamp | No | Server-generated record creation time. |

### events

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 7. |
| id | integer | No | Stable primary key for this dataset. |
| ticket_id | integer | No | Parent ticket join key. |
| actor_id | integer | No | Account responsible for the recorded action. |
| kind | text | No | Event type such as created, claimed, status_changed, reopened, reassigned, priority_override, duplicate_linked. |
| visibility | text | No | public or internal audience. |
| before | JSON text | No | JSON object of stable IDs/values and available label snapshots before a change. |
| after | JSON text | No | JSON object of stable IDs/values and available label snapshots after a change. |
| reason | text | Yes | Optional explanation; audience is indicated by visibility. |
| created_at | UTC timestamp | No | Server-generated record creation time. |

### attachments

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 7. |
| id | integer | No | Stable primary key for this dataset. |
| ticket_id | integer | No | Parent ticket join key. |
| message_id | integer | Yes | Parent message; blank means initial/public ticket attachment. |
| uploader_id | integer | No | Account that uploaded the file. |
| original_filename | text | No | Display filename only, never a storage path. |
| content_type | text | No | Validated MIME type. |
| size | integer | No | Byte count. |
| scan_status | text | No | Compatibility status values: `pending` (Saving), `approved` (Ready after file validation and private storage), `scan_failed` (Upload unavailable — retry), `rejected`, or `storage_failed` (Upload failed — select file again). The current portal performs file-type/content validation and storage-integrity checks but no antivirus scan; historical status values remain exportable and unavailable files remain blocked. |
| created_at | UTC timestamp | No | Server-generated record creation time. |

### companies (groups)

The database flag `accounts_company.archived` controls availability for new cases and assignments. The version 7 export keeps its original columns and includes archived groups when their cases match the export filters.

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 7. |
| id | integer | No | Stable primary key for this dataset. |
| name | text | No | Current lookup label. |

### categories

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 7. |
| id | integer | No | Stable primary key for this dataset. |
| name | text | No | Current lookup label. |
| active | boolean | No | Whether the category can be selected on new cases. |

### components

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 7. |
| id | integer | No | Stable primary key for this dataset. |
| name | text | No | Current lookup label. |
| sort_order | integer | No | Legacy field; choices are now alphabetical. |
| active | boolean | No | Whether the choice can be selected for new cases. |
| is_fallback | boolean | No | Whether the component is a General/Not sure fallback. |

## Example PostgreSQL queries

Run against a future read-only connection or an isolated analytical copy. No external database credentials are provisioned by this implementation.

```sql
-- One row per group/functional-module combination, without joining child rows.
SELECT company_id, component_id, count(*) AS tickets
FROM tickets_ticket GROUP BY company_id, component_id;

-- Review private priority overrides.
SELECT id, requester_priority, staff_priority_override,
       coalesce(staff_priority_override, requester_priority) AS effective_priority
FROM tickets_ticket WHERE staff_priority_override IS NOT NULL;

-- Durations without message/attachment join multiplication.
SELECT t.id,
       extract(epoch FROM (t.first_response_at - t.created_at)) AS first_response_seconds,
       CASE WHEN t.status IN ('solution_given', 'closed', 'closed_without_response') THEN
           extract(epoch FROM (t.resolved_at - t.created_at)) END AS latest_resolution_seconds
FROM tickets_ticket t;
```

Later BI connections should use a dedicated read-only role on curated views, with audit and retention policies. Do not give analytical tools the application account or unrestricted authentication tables.

The portal displays `component` as **Functional Module**, with editable SAP Business One starting choices. Schema v6 keeps `component_id` and `components.csv` compatible with existing schema-v5 analysis integrations.

The legacy `components.sort_order` export field is retained for compatibility; module choices now display alphabetically and Settings no longer edits this field. Configuration events reference either a category or a functional module.

Permanent deletion clears the category/module foreign key on existing tickets and configuration events. Ticket labels preserve the deleted name; configuration audit payloads retain names and IDs. Deleted choices are absent from lookup exports and cannot be selected on new tickets. The `category_label` and `component_label` fields preserve those labels in schema v6.

Issue descriptions use `Ticket.issue_format` (`plain` for existing cases; `html` for basic formatted descriptions). HTML is limited to paragraphs, line breaks, bold, italic, underline, lists and spans. Typography styles use explicit font, size, alignment and colour allowlists; scripts, event handlers, links and arbitrary CSS are removed. Messages use `Message.body_format` with the same plain/html distinction. Ticket and message CSV files keep their existing text columns and export formatted content as plain text.

Upload defaults are stored in `tickets_uploadpolicy` (singleton ID 1): `allowed_types`, `max_file_mb`, `max_files`, `max_batch_mb`, `max_case_mb`, and optimistic-lock `version`. Sizes use decimal MB (1,000,000 bytes); zero case storage means unlimited. `tickets_ticket.upload_policy_override` is an empty JSON object for inherited defaults, or a complete five-field policy snapshot. These settings are not added to CSV exports. Default edits use configuration-event before/after `upload_policy` payloads; case edits use internal `upload_policy_changed` events with before/after values, inheritance flags and a reason.

The requester name can be entered when a ticket is created. Requester and group submission labels can be edited through **Edit details**. The `requester_id` and `company_id` remain linked to the selected customer account and case group; label edits do not change access or the account. Case contact details are copied from the requester profile at submission unless entered explicitly, and later case edits do not change the account profile. Contact details are not in the CSV schema; use the protected application data for case-level contacts.

The support queue's Group column displays and sorts by the linked group's current name. Search matches both current and saved group names. The account-owner section shows the requester's current group. Case contacts and historical exports retain their saved labels. The Company column displays the submitted company name, falling back to the saved group name when the original company label is blank.

## Activity log and settings

Changing **entries per page** below the case list saves the preferred size in `accounts_user.cases_per_page` for that account across queues and devices. The default is 30, with a range of 1 to 500. A link with a `per_page` parameter overrides the size for that view without changing the saved preference.

Settings groups personal preferences, system configuration, communications, audit/reports and administration. Categories, functional modules, session timeout, case lifecycle and upload/storage policies share the System configuration section. Existing permissions still govern each item.

Administrators can open **Settings → Audit & reports → Activity log**, filter by date, username, action or case reference, and download the filtered records as CSV. Support staff with report permission retain their existing Data exports access; the portal-wide activity log is administrator-only. Times on screen follow the user's time zone; CSV timestamps use UTC, and spreadsheet formula prefixes are escaped.

`accounts_activitylog` stores time, actor ID and username snapshot, action, record type/ID, optional case ID, outcome and selected metadata. It records sign-in/out and failed sign-ins, observed session expiry, case views and lifecycle changes, replies/internal notes, file storage outcomes and served downloads/previews, account/permission/group changes, configuration changes, verification, email review/retry and exports. Failed sign-ins are anonymous; no credentials are copied. Password hashes, verification/reset tokens, request bodies, message bodies and file contents are excluded. Before/after values are limited to approved profile, case-contact and configuration fields.

The log is read-only through the portal and survives deletion of a case or account. It is not a tamper-proof external ledger: database administrators can modify it. No automatic log deletion is enabled. Existing case, message, configuration and export records can be imported with `manage.py backfill_activity`; source references make repeated imports safe. Unrecorded historical sign-ins, views and downloads cannot be recovered. Only session expiry observed while the session still identifies the user can be attributed; a session already discarded by Django has no actor to record. Routine navigation, keystrokes and unsuccessful form validation that returns HTTP 200 are not logged.
