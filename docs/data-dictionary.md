# Reporting data dictionary (schema v7)

[Project home](../README.md) · [All guides](README.md) · [Case lifecycle](case-lifecycle.md) · [Developer guide](developer.md)

Use this reference to import the seven staff CSV datasets, join them without double-counting cases and interpret the portal's reporting fields.

[Download and access](#download-and-access) · [Import and joins](#import-and-relationships) · [Groups and companies](#groups-and-companies) · [Classification](#classification) · [Metrics](#metrics) · [Field definitions](#field-definitions) · [SQL examples](#example-postgresql-queries) · [Activity log](#activity-log-and-settings)

## Download and access

Open **Settings → Audit & reports → Data exports** with an active Support or administrator account and the `tickets.export_reports` permission. Django grants this permission to active superusers. Each download records an audit event.

**Keep these files internal.** They contain staff notes, private priorities and audit history. Never share them with requesters. The exporter excludes passwords, tokens, file bytes and private storage keys. Treat free text as confidential.

| Portal download | Dataset | One row represents | Join |
| --- | --- | --- | --- |
| Cases | [`tickets`](#tickets) | A case | `company_id` → `companies.id`, `category_id` → `categories.id`, `component_id` → `components.id` |
| Messages | [`messages`](#messages) | A reply or internal note | `ticket_id` → `tickets.id` |
| Activity history | [`events`](#events) | A case event | `ticket_id` → `tickets.id` |
| Attachments | [`attachments`](#attachments) | A file attempt, including failures and rejections | `ticket_id` → `tickets.id` and optional `message_id` → `messages.id` |
| Groups | [`companies`](#companies-groups) | A referenced customer group | `id` is stable across renames |
| Categories | [`categories`](#categories) | A referenced category | `id` is stable across renames |
| Functional modules | [`components`](#components) | A referenced functional module | `id` is stable across renames |

The [administrator activity log](#activity-log-and-settings) has its own permissions and CSV format. **Activity history** above covers events for the selected cases.

## Import and relationships

1. **Choose the cases.** In the support queue, apply filters and select **Export filtered cases** for a cases-only CSV. In **Data exports**, check **Current selection** before downloading related datasets. Use the same filters throughout. The created-date range applies to case creation. An invalid range stops the export.
2. **Include archived cases deliberately.** Normal queues and exports exclude archived cases. Select the archived queue to export them separately. Archiving retains status, ownership, conversation and files.
3. **Keep downloads together.** The portal fixes the selected case IDs once per download. Child datasets contain only records for those IDs. Lookups contain only referenced rows. Each download is independent, so edits between files can change the selection or values. Export during a quiet period or use an isolated read-only snapshot for a point-in-time analysis.
4. **Join on IDs.** Count cases from `tickets`. Aggregate each child dataset by `ticket_id` before joining totals. Joining two messages and three file attempts directly would produce six rows for one case.
5. **Investigate unmatched links.** A `duplicate_of_id` can point outside the selection. Include the original case, checking archived cases separately if needed. User IDs refer to provisioned accounts. There is no user credentials export or separate company lookup.

### CSV format

Files follow `support-<dataset>-v7.csv`, for example `support-tickets-v7.csv`. The [export implementation](../tickets/reporting.py) writes a header row, then records in primary-key order.

| Property | Import rule |
| --- | --- |
| Encoding and structure | UTF-8 with a byte order mark (BOM), comma delimiter, all cells quoted and CRLF record endings. Use a CSV parser to preserve embedded quotes and newlines. |
| Version | The first column is `schema_version`. Its value is `7` on every data row. |
| Missing values | Empty cells indicate null or absent optional values. Preserve them separately from zero and `false`. |
| Identifiers | Read IDs as integers or text. Avoid floating-point conversion and scientific notation. |
| Booleans | `true` or `false` |
| Dates and times | Dates use `YYYY-MM-DD`. Timestamps use ISO 8601 UTC with `+00:00`. Durations use numeric calendar seconds. |
| Spreadsheet protection | Text beginning with `=`, `+`, `-` or `@`, even after whitespace, receives a leading apostrophe. The same applies to an initial tab, newline or carriage return. Keep the prefix when opening the file in a spreadsheet. |

### Changes from older schemas

| Upgrade | Importer change |
| --- | --- |
| v6 to v7 | Accept version 7 for every dataset. Add `entity_id` and `entity_name_at_submission` to `tickets`. All other columns are unchanged. |
| v5 to v6 | Remove the deprecated `tickets.reopen_count` column. The `component_id` field and `components` dataset remain compatible with v5 integrations. |

If your importer checks an exact column list or version, apply each relevant change before loading the new files.

## Groups and companies

A **Group** is a customer organisation with one active parent company and any subsidiaries. Business groups are separate from authentication role groups. The historical database names differ from the labels in the portal.

| Portal label | Model and link | Display name |
| --- | --- | --- |
| Group | `accounts.Company`, `company`, `company_id` | `companies.name` is current. `company_name_at_submission` is saved with the case. |
| Company | `accounts.Entity`, `entity`, `entity_id` | Use `entity_name_at_submission`. Fall back to `company_name_at_submission` when blank. |

Every case links to a group and a company within it, including cases for the parent itself. The [migration](developer.md#upgrade-an-existing-database) links older cases without a company to the group's parent and preserves their original labels.

- **Selection and access.** Customers select active companies within their assigned group. Support can select any active group when submitting on a customer's behalf. This leaves the requester profile unchanged. Group assignment permits summary access without granting access to another customer's conversation.
- **Queue display.** The support queue displays and sorts by the current group name. Search matches current and saved group names. The account-owner section shows the requester's current group. The Company column uses the submitted name with the fallback above.
- **Saved names.** The requester name can be entered at creation. **Edit details** can change the saved requester and group labels without changing `requester_id`, `company_id`, the account or access. Case contacts and historical exports use the saved labels.
- **Contact details.** At submission, the portal copies the requester's profile details unless explicit values are provided. Later case edits leave the account profile unchanged. Case-level contacts are available only in protected application data and have no dedicated CSV columns.

## Classification

Category and functional module are independent. New portal cases require both. Older unclassified cases can have a blank `category_id`. Join `category_id` to `categories.id` and `component_id` to `components.id`.

Staff can add, rename and permanently delete choices in **Settings → Cases**. The editable starting modules follow the [SAP Business One Main Menu modules](https://help.sap.com/doc/saphelpiis_hc_b1_image_repository_consultant_training_basic_b1_90_tb1000_01_02_pdf/9.0/en-US/B1_90_TB1000_01_02.pdf). The portal displays `component` as **Functional Module** and lists choices alphabetically. Settings no longer edits the legacy `components.sort_order` field.

When staff delete a choice, the portal clears its foreign key on cases and configuration events. The case history survives. The `category_label` and `component_label` fields preserve the deleted names, as in v6. Configuration events refer to a category or a functional module and retain names and IDs in their audit payloads. Deleted choices disappear from lookup exports and cannot be selected for new cases.

## Metrics

Use [case transitions](case-lifecycle.md) and the current `status` when interpreting dates. All elapsed times include waiting periods and use calendar time. They do not measure a business-hours service level.

| Field | Calculation or interpretation |
| --- | --- |
| `first_response_seconds` | `first_response_at` minus `created_at`. Blank until the first public staff reply and retained across reopenings. Staff entering the case, internal notes and handovers do not count. |
| `latest_resolution_seconds` | `resolved_at` minus `created_at` only for `solution_given`, `closed` or `closed_without_response` with a recorded resolution. Blank for pending cases and duplicates closed without a proposed solution. |
| `unanswered_since` | Start of the current **Awaiting support** period. Initial submission starts the clock. Completed cases have no pending response clock. |
| `resolved_at` and `closed_at` | Most recent historical resolution and closure times, even after reopening. Use `events` for every cycle. |
| `public_updated_at` and `internal_updated_at` | Public status changes advance the public timestamp. Private priority changes, internal notes and handovers affect internal activity only. |

A public support reply requires **Request customer response** or **Propose a solution**. These move the case to **Awaiting customer** or **Solution proposed** and clear the pending-support clock. Internal notes leave the clock alone. A customer reply or **Issue not resolved** feedback returns the case to **Awaiting support**.

### Case status codes

| Export value | Portal label |
| --- | --- |
| `pending_support` | Awaiting support |
| `pending_customer` | Awaiting customer |
| `waiting_third_party` | Awaiting third party |
| `solution_given` | Solution proposed |
| `closed` | Closed |
| `closed_without_response` | Closed without response |

## Field definitions

The tables follow CSV column order. **Optional** means the exported cell may be blank. Each `id` is unique within its own dataset.

[Cases](#tickets) · [Messages](#messages) · [Events](#events) · [Attachments](#attachments) · [Groups](#companies-groups) · [Categories](#categories) · [Functional modules](#components)

### tickets

| Field | Type | Optional | Meaning |
| --- | --- | --- | --- |
| `schema_version` | text | No | Export schema version, currently 7. |
| `id` | integer | No | Stable primary key for this dataset. |
| `reference` | text | No | Human-readable case reference in the form `TKT-00001`. |
| `requester_id` | integer | No | Account that owns the request. |
| `created_by_id` | integer | No | Account that entered the initial case, including staff acting on behalf of a customer. |
| `company_id` | integer | No | Protected group reference. The saved group name is separate. |
| `requester_name_at_submission` | text | No | Saved requester display name. Editable through **Edit details**. |
| `company_name_at_submission` | text | No | Saved group name. Editable through **Edit details**. |
| `entity_id` | integer | No | Protected company reference within the recorded group, including the parent company. |
| `entity_name_at_submission` | text | Yes | Submitted company name, retained after renames. May be blank on older cases linked to the parent during migration. |
| `subject` | text | No | Short issue summary. |
| `category_id` | integer | Yes | Independent category lookup. Blank on older unclassified cases or after deletion. |
| `component_id` | integer | Yes | Functional module lookup. Blank after deletion. |
| `category_label` | text | No | Current category name, preserved deleted name or `Uncategorised`. |
| `component_label` | text | No | Current module name, preserved deleted name or `Not specified`. |
| `scenario` | text | No | Context and reproduction steps. |
| `expected_result` | text | Yes | Intended behaviour. |
| `actual_result` | text | Yes | Observed behaviour or error. |
| `issue_date` | date | Yes | Occurrence date supplied by the requester. Separate from submission time and any due date. |
| `requester_priority` | text | No | Submitted priority of `low`, `normal`, `high` or `urgent`. |
| `staff_priority_override` | text | Yes | Optional private priority correction. |
| `effective_priority` | text | No | Staff override when present, otherwise the submitted priority. |
| `status` | text | No | Current [case status code](#case-status-codes). |
| `owner_id` | integer | Yes | Current assigned staff account. Blank if unassigned. |
| `archived_at` | UTC timestamp | Yes | Staff archive time. Blank until archived. See [selection rules](#import-and-relationships). |
| `created_at` | UTC timestamp | No | Server-generated record creation time. |
| `public_updated_at` | UTC timestamp | No | Most recent public case activity. |
| `internal_updated_at` | UTC timestamp | No | Most recent case workflow or message activity, including private changes. |
| `first_response_at` | UTC timestamp | Yes | First public staff reply. |
| `last_requester_activity_at` | UTC timestamp | Yes | Latest public requester message. Use `created_at` for the initial submission. |
| `last_staff_response_at` | UTC timestamp | Yes | Most recent public staff message. |
| `unanswered_since` | UTC timestamp | Yes | Start of the current **Awaiting support** period. Blank in other states. |
| `resolved_at` | UTC timestamp | Yes | Most recent historical resolution time. |
| `closed_at` | UTC timestamp | Yes | Most recent historical closure time. |
| `resolved_by_id` | integer | Yes | Staff account that most recently resolved the case. |
| `duplicate_of_id` | integer | Yes | Staff-only link to the original case, which may fall outside the selection. |
| `first_response_seconds` | decimal seconds | Yes | Numeric calendar seconds from creation to first public response. |
| `latest_resolution_seconds` | decimal seconds | Yes | Calendar seconds to the latest proposed solution. See [metrics](#metrics) for eligible states. |

### messages

| Field | Type | Optional | Meaning |
| --- | --- | --- | --- |
| `schema_version` | text | No | Export schema version, currently 7. |
| `id` | integer | No | Stable primary key for this dataset. |
| `ticket_id` | integer | No | Parent ticket join key. |
| `author_id` | integer | No | Message author account. |
| `body` | text | No | Plain-text message, including internal notes in these staff datasets. |
| `visibility` | text | No | Audience of `public` or `internal`. |
| `created_at` | UTC timestamp | No | Server-generated record creation time. |

### events

| Field | Type | Optional | Meaning |
| --- | --- | --- | --- |
| `schema_version` | text | No | Export schema version, currently 7. |
| `id` | integer | No | Stable primary key for this dataset. |
| `ticket_id` | integer | No | Parent ticket join key. |
| `actor_id` | integer | Yes | Account responsible for the action. Automated reminders can have no actor. |
| `kind` | text | No | Event type, for example `created`, `claimed`, `status_changed`, `reopened`, `reassigned`, `priority_override` or `duplicate_linked`. |
| `visibility` | text | No | Audience of `public` or `internal`. |
| `before` | JSON text | No | JSON object of stable IDs/values and available label snapshots before a change. |
| `after` | JSON text | No | JSON object of stable IDs/values and available label snapshots after a change. |
| `reason` | text | Yes | Explanation of the action. `visibility` determines the audience. |
| `created_at` | UTC timestamp | No | Server-generated record creation time. |

### attachments

| Field | Type | Optional | Meaning |
| --- | --- | --- | --- |
| `schema_version` | text | No | Export schema version, currently 7. |
| `id` | integer | No | Stable primary key for this dataset. |
| `ticket_id` | integer | No | Parent ticket join key. |
| `message_id` | integer | Yes | Parent message. Blank for an initial public case attachment. |
| `uploader_id` | integer | No | Account that uploaded the file. |
| `original_filename` | text | No | Display filename only, never a storage path. |
| `content_type` | text | No | Validated MIME type. |
| `size` | integer | No | Byte count. |
| `scan_status` | text | No | [File status code](#file-status-codes) for a current or historical storage attempt. |
| `created_at` | UTC timestamp | No | Server-generated record creation time. |

#### File status codes

The portal checks file type, content and storage integrity. It performs no antivirus scan. Historical `scan_status` values remain exportable and unavailable files remain blocked.

| Export value | Portal meaning |
| --- | --- |
| `pending` | Saving |
| `approved` | Ready after validation and private storage |
| `scan_failed` | Upload unavailable — retry |
| `rejected` | Rejected |
| `storage_failed` | Upload failed — select file again |

### companies (groups)

The database flag `accounts_company.archived` controls availability for new cases and assignments. Schema v7 keeps the original columns and includes archived groups when their cases match the filters.

| Field | Type | Optional | Meaning |
| --- | --- | --- | --- |
| `schema_version` | text | No | Export schema version, currently 7. |
| `id` | integer | No | Stable primary key for this dataset. |
| `name` | text | No | Current lookup label. |

### categories

| Field | Type | Optional | Meaning |
| --- | --- | --- | --- |
| `schema_version` | text | No | Export schema version, currently 7. |
| `id` | integer | No | Stable primary key for this dataset. |
| `name` | text | No | Current lookup label. |
| `active` | boolean | No | Whether the category can be selected on new cases. |

### components

| Field | Type | Optional | Meaning |
| --- | --- | --- | --- |
| `schema_version` | text | No | Export schema version, currently 7. |
| `id` | integer | No | Stable primary key for this dataset. |
| `name` | text | No | Current lookup label. |
| `sort_order` | integer | No | Legacy ordering value retained for compatibility. Choices now appear alphabetically. |
| `active` | boolean | No | Whether the choice can be selected for new cases. |
| `is_fallback` | boolean | No | Whether this module is a General/Not sure fallback. |

## Example PostgreSQL queries

Run these read-only examples on an isolated analytical copy or a dedicated read-only connection. They query database tables directly and do not apply portal queue filters. The portal provisions no external database credentials.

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

For future business intelligence connections, use a dedicated read-only role on curated views with audit and retention policies. Never give analytical tools the application account or unrestricted access to authentication tables.

## Activity log and settings

### Administrator activity log

Administrators can open **Settings → Audit & reports → Activity log**, filter by date, username, action or case reference and download the filtered records. Support staff with report permission retain **Data exports** access. Only administrators can use the portal-wide activity log.

The screen uses the user's time zone. [`activity-log.csv`](../accounts/activity_views.py) uses UTC and the same spreadsheet protection as staff exports. Its columns are `id`, `time_utc`, `user`, `action`, `record_type`, `record_id`, `case_id`, `result` and `details`. The download excludes its own export event and later activity.

| Scope | What the log contains |
| --- | --- |
| Record | `accounts_activitylog` stores time, actor ID and username snapshot, action, record type and ID, optional case ID, outcome and selected metadata. |
| Access and cases | Sign-in, sign-out, failed sign-ins, observed session expiry, case views, lifecycle changes, replies, internal notes, file storage outcomes and served downloads or previews |
| Administration | Account, permission, group and configuration changes, verification, email review or retry, and exports |
| Privacy | Failed sign-ins are anonymous. No credentials, password hashes, verification or reset tokens, request bodies, message bodies or file contents are copied. Before and after values are limited to approved profile, case-contact and configuration fields. |

The log is read-only through the portal and survives deletion of a case or account. Database administrators can modify it. No automatic log deletion is enabled.

- **Historical import.** [`manage.py backfill_activity`](../accounts/management/commands/backfill_activity.py) imports existing case, message, configuration and export records. Source references make repeated imports safe. Unrecorded sign-ins, views and downloads cannot be recovered.
- **Coverage limits.** Session expiry is attributable only while the observed session identifies the user. Django may already have discarded it. Routine navigation, keystrokes and failed form validation returning HTTP 200 are outside the log.

### Application settings behind the reports

**Settings** shows only actions available to the signed-in user. **People & access** includes assignments and session timeout. **Cases** holds categories, functional modules, case lifecycle and upload policies. **Workspace** covers email and branding. **System** contains backups and software updates. Reporting permissions control **Audit & reports**. Everyone can edit their own **Personal** settings.

| Setting | Stored value and reporting effect |
| --- | --- |
| Queue page size | **Entries per page** saves `accounts_user.cases_per_page` across queues and devices. The default is 30 and the range is 1–500. A `per_page` link overrides one view without saving the new value. |
| Formatted content | `Ticket.issue_format` and `Message.body_format` distinguish `plain` (including existing cases) from `html`. The ticket description fields and message body export as plain text. |
| Allowed formatting | Paragraphs, line breaks, bold, italic, underline, lists and spans are supported. Font, size, alignment and colour use explicit allowlists. The portal removes scripts, event handlers, links and arbitrary CSS. |
| Upload defaults | `tickets_uploadpolicy` has singleton ID 1. It stores `allowed_types`, `max_file_mb`, `max_files`, `max_batch_mb`, `max_case_mb` and optimistic-lock `version`. One MB is 1,000,000 bytes. A zero case limit means unlimited storage. |
| Case overrides | `tickets_ticket.upload_policy_override` holds an empty JSON object for inherited defaults or a complete five-field snapshot. The policy settings have no dedicated CSV columns. |
| Policy history | Default changes record before and after `upload_policy` payloads in configuration events. Internal `upload_policy_changed` case events include before and after values, inheritance flags and a reason. |
