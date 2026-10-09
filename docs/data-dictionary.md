# Support reporting data dictionary — schema v5

## Classification

Category and Functional Module are independent. New portal tickets require both; older unclassified cases retain null category IDs. `category_id` joins the `categories` export (`id`, `name`, `active`). The stable `component_id` and `components` export names refer to Functional Modules. Staff can add, rename, and permanently delete categories and modules in Settings without deleting case history.

Starting module choices follow [SAP Business One Main Menu modules](https://help.sap.com/doc/saphelpiis_hc_b1_image_repository_consultant_training_basic_b1_90_tb1000_01_02_pdf/9.0/en-US/B1_90_TB1000_01_02.pdf) and are editable for your installation.

All datasets require an active Support/admin account plus `tickets.export_reports`. Administrator status grants this permission through Django. These exports contain internal information and must not be shared with requesters. No passwords, tokens, file bytes or private storage keys are exported.

Schema v5 includes the independent category column and categories dataset, plus archive-state reporting. Existing category and component IDs are unchanged. Update downstream imports to accept the current v5 columns and `archived_at` field.

## Import and relationships

CSV is UTF-8 with BOM, all cells quoted, comma delimited and CRLF record terminators. Embedded newlines and quotes are retained. `schema_version` is `5` in every row. Empty cells represent null/absent optional values. Booleans are `true`/`false`. Dates use YYYY-MM-DD; timestamps use ISO 8601 UTC with `+00:00`; durations are numeric calendar seconds. Preserve IDs as integers/text, never floating-point scientific notation.

Leading `=`, `+`, `-`, `@` (including after whitespace), or a leading tab/newline/carriage return is neutralized by prefixing an apostrophe. This applies only to text cells. Do not strip that protection before opening exports in a spreadsheet.

| Dataset | Grain | Relationships |
|---|---|---|
| tickets | One row per ticket | company_id → companies.id; category_id → categories.id; component_id → components.id |
| messages | One row per message | ticket_id → tickets.id |
| events | One row per ticket event | ticket_id → tickets.id |
| attachments | One row per file attempt, including failed/rejected | ticket_id → tickets.id; nullable message_id → messages.id |
| companies | One row per selected company | Stable company id; labels may change |
| categories | One row per selected category | Stable category id; labels may change |
| components | One row per selected component | Stable component id; labels may change |

Apply the same queue filters when downloading related datasets. Ticket IDs are materialized once per download; each child export is restricted to that selection and lookup exports include only referenced records. Each HTTP download is independent: concurrent edits between downloads may change selection or rows. For a point-in-time analysis, export during a quiet period or use a future read-only snapshot connection. `duplicate_of_id` can refer outside the current selection; export all cases if you need the original row. User IDs reference provisioned accounts; no user credential dataset is exported.

## Metrics

- First response seconds = first public staff reply minus created_at. Staff entering the initial ticket, internal notes and handovers do not count. Null until a public response exists; retained through reopen cycles.
- Latest resolution seconds = latest resolved_at minus created_at, including waits, only while currently Solution Given, Closed or Closed Without Response. Null for active/unresolved cases or cases closed only as duplicates without a proposed solution.
- Reopen count = count of `reopened` events, including Not solved feedback on a proposed solution; finished cases cannot reopen.
- unanswered_since = start of the current Pending Support period. Initial submission starts it; repeated requester messages preserve it. A staff reply with **Keep current status** leaves the pending clock unchanged; switching to Pending Customer, Pending for third party or Solution Given clears it. A customer reply or Not solved feedback starts a new pending period. Completed cases have no pending response clock. Elapsed hours are calendar time, not a business-hours SLA.
- resolved_at/closed_at preserve the most recent historical times even when a case is reopened. Events retain every cycle; use status together with historical timestamps.
- Public/internal updated times are separate. Private priority changes, internal notes and handover do not change the public timestamp. Public status changes do.

## Field definitions

### tickets

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 5. |
| id | integer | No | Stable primary key for this dataset. |
| reference | text | No | Human-readable TKT ticket reference. |
| requester_id | integer | No | Account that owns the request. |
| created_by_id | integer | No | Account that entered the initial case; may be staff acting on behalf. |
| company_id | integer | Yes | Company recorded at submission; null after company deletion. The company-name snapshot is retained. |
| requester_name_at_submission | text | No | Requester display-name snapshot. |
| company_name_at_submission | text | No | Company-name snapshot. |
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
| status | text | No | `pending_support`, `pending_customer`, `waiting_third_party` (shown as Pending for third party), `solution_given`, `closed` or `closed_without_response`. |
| archived_at | UTC timestamp | Yes | Staff archive time; null for cases in active queues. |
| owner_id | integer | Yes | Current assigned staff account; nullable if unassigned. |
| created_at | UTC timestamp | No | Server-generated record creation time. |
| public_updated_at | UTC timestamp | No | Most recent public case activity. |
| internal_updated_at | UTC timestamp | No | Most recent case workflow or message activity, including private changes. |
| first_response_at | UTC timestamp | Yes | First public staff reply. |
| last_requester_activity_at | UTC timestamp | Yes | Most recent public requester message. Initial input is represented by created_at. |
| last_staff_response_at | UTC timestamp | Yes | Most recent public staff message. |
| unanswered_since | UTC timestamp | Yes | Start of the current Pending Support period; null in other statuses. |
| resolved_at | UTC timestamp | Yes | Most recent historical resolution time. |
| closed_at | UTC timestamp | Yes | Most recent historical closure time. |
| resolved_by_id | integer | Yes | Staff account that most recently resolved the case. |
| duplicate_of_id | integer | Yes | Original ticket, staff-only reference; may lie outside the filtered selection. |
| first_response_seconds | decimal seconds | Yes | Numeric calendar seconds from creation to first public response. |
| latest_resolution_seconds | decimal seconds | Yes | Numeric seconds to latest proposed solution; null in pending states or when no solution was proposed. |
| reopen_count | integer | No | Number of `reopened` events, including Not solved feedback. |

### messages

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 5. |
| id | integer | No | Stable primary key for this dataset. |
| ticket_id | integer | No | Parent ticket join key. |
| author_id | integer | No | Message author account. |
| body | text | No | Plain-text message, including internal notes in these staff datasets. |
| visibility | text | No | public or internal audience. |
| created_at | UTC timestamp | No | Server-generated record creation time. |

### events

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 5. |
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
| schema_version | text | No | Export schema version, currently 5. |
| id | integer | No | Stable primary key for this dataset. |
| ticket_id | integer | No | Parent ticket join key. |
| message_id | integer | Yes | Parent message; blank means initial/public ticket attachment. |
| uploader_id | integer | No | Account that uploaded the file. |
| original_filename | text | No | Display filename only, never a storage path. |
| content_type | text | No | Validated MIME type. |
| size | integer | No | Byte count. |
| scan_status | text | No | pending/approved/scan_failed/rejected/storage_failed. |
| created_at | UTC timestamp | No | Server-generated record creation time. |

### companies

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 5. |
| id | integer | No | Stable primary key for this dataset. |
| name | text | No | Current lookup label. |

### categories

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 5. |
| id | integer | No | Stable primary key for this dataset. |
| name | text | No | Current lookup label. |
| active | boolean | No | Whether the category can be selected on new cases. |

### components

| Field | Type | Nullable/optional | Meaning |
|---|---|---|---|
| schema_version | text | No | Export schema version, currently 5. |
| id | integer | No | Stable primary key for this dataset. |
| name | text | No | Current lookup label. |
| sort_order | integer | No | Legacy field; choices are now alphabetical. |
| active | boolean | No | Whether the choice can be selected for new cases. |
| is_fallback | boolean | No | Whether the component is a General/Not sure fallback. |

## Example PostgreSQL queries

Run against a future read-only connection or an isolated analytical copy. No external database credentials are provisioned by this implementation.

```sql
-- One row per company/component combination, without joining child rows.
SELECT company_id, component_id, count(*) AS tickets
FROM tickets_ticket GROUP BY company_id, component_id;

-- Review private priority overrides.
SELECT id, requester_priority, staff_priority_override,
       coalesce(staff_priority_override, requester_priority) AS effective_priority
FROM tickets_ticket WHERE staff_priority_override IS NOT NULL;

-- Durations and reopen counts without message/attachment join multiplication.
SELECT t.id,
       extract(epoch FROM (t.first_response_at - t.created_at)) AS first_response_seconds,
       CASE WHEN t.status IN ('solution_given', 'closed', 'closed_without_response') THEN
           extract(epoch FROM (t.resolved_at - t.created_at)) END AS latest_resolution_seconds,
       (SELECT count(*) FROM tickets_ticketevent e
        WHERE e.ticket_id=t.id AND e.kind='reopened') AS reopen_count
FROM tickets_ticket t;
```

Later BI connections should use a dedicated read-only role on curated views, with audit and retention policies. Do not give analytical tools the application account or unrestricted authentication tables.

The portal displays `component` as **Functional Module**, with editable SAP Business One starting choices. Schema v5 keeps `component_id` and `components.csv` unchanged for existing analysis integrations.

The legacy `components.sort_order` export field is retained for compatibility; module choices now display alphabetically and Settings no longer edits this field. Configuration events reference either a category or a functional module.

Permanent deletion clears the category/module foreign key on existing tickets and configuration events. Ticket labels preserve the deleted name; configuration audit payloads retain names and IDs. Deleted choices are absent from lookup exports and cannot be selected on new tickets. Schema v5 includes `category_label` and `component_label` for analysis of these cases.

Issue descriptions use `Ticket.issue_format` (`plain` for existing cases; `html` for basic formatted descriptions). HTML is limited to paragraphs, line breaks, bold, italic, underline, lists and spans. Typography styles use explicit font, size, alignment and colour allowlists; scripts, event handlers, links and arbitrary CSS are removed. Messages use `Message.body_format` with the same plain/html distinction. Ticket and message CSV files keep their existing text columns and export formatted content as plain text.

Upload defaults are stored in `tickets_uploadpolicy` (singleton ID 1): `allowed_types`, `max_file_mb`, `max_files`, `max_batch_mb`, `max_case_mb`, and optimistic-lock `version`. Sizes use decimal MB (1,000,000 bytes); zero case storage means unlimited. `tickets_ticket.upload_policy_override` is an empty JSON object for inherited defaults, or a complete five-field policy snapshot. These settings are not added to CSV exports. Default edits use configuration-event before/after `upload_policy` payloads; case edits use internal `upload_policy_changed` events with before/after values, inheritance flags and a reason.

Requester and company submission labels can be edited when a ticket is created or through **More details**. The `requester_id` and `company_id` remain linked to the selected customer account and its configured company; label edits do not change access or the account. Case contact details are copied from the requester profile at submission unless entered explicitly, and later case edits do not change the account profile. Contact details are not in the CSV schema; use the protected application data for case-level contacts.

## Archive records (schema 5)

Ticket exports include `archived_at`, an optional ISO 8601 UTC timestamp. Staff queues and exports exclude archived cases by default; use `queue=archived` to export archived records. Archiving preserves the prior ticket status, ownership, conversation, and files. Restoring clears the timestamp.
