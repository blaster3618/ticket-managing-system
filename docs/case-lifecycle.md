# Case lifecycle

Submitted tickets start in **Pending Support**. Claiming, reassignment, classification, priority changes and internal notes do not change the status.

The sidebar's collapsible **Waiting** group contains **Pending Support**, **Pending Customer** and **Pending for third party**. Staff can select Pending for third party with a public explanation, then return the case to Pending Support when work resumes. Customer replies or accepted files also return it to Pending Support. Third-party waiting does not start a solution deadline.

| Event | Result |
| --- | --- |
| Staff requests a customer response | Pending Customer |
| Staff follows up while Pending Customer | Pending Customer |
| Customer replies or supplies accepted files | Pending Support |
| Staff proposes a solution on an owned Pending Support case | Solution Given |
| Customer confirms the solution | Closed |
| Customer selects Not solved or replies to a proposed solution | Pending Support |
| The configured solution deadline passes without a response | Closed Without Response |

The **After reply** control defaults to **Keep current status**. Staff can choose another state when the public reply requests a response or proposes a solution. A follow-up on Solution Given preserves its deadline. Staff may record the customer's confirmation or Not solved feedback with a public explanation. Closed and Closed Without Response are final: further replies or uploads require a new ticket. The existing duplicate-case closure and archive/restore workflows remain available; restoring an archive does not reopen a finished case.

## Admin configuration

Settings → **Case lifecycle** contains an optional timeout in calendar days. It starts blank: automatic closure is disabled. Only an active admin can change it. Setting or changing the value recalculates deadlines for current Solution Given cases from the latest proposal time; clearing it cancels those deadlines. A shorter value may make an existing case immediately due. Customer replies and accepted files cancel the deadline. Archived cases are not automatically closed.

Run the application worker alongside the web server:

```powershell
powershell -File .\start-local.ps1 -AutomationWorker
```

It checks deadlines every 60 seconds, including when email is disabled. Keep this second terminal open; Ctrl+C stops the worker. On deployment, supervise `python manage.py process_mail --interval 60` as an application service. This does not depend on a Codex automation.

## Existing data and reports

Migration 0020 (after schema migration 0019) maps New, In progress and Waiting for third party to Pending Support; Waiting for requester to Pending Customer; Resolved to Solution Given. Closed stays Closed. It preserves users, cases, messages and historical event values. No timeout is assigned during migration. Take an encrypted backup before applying this irreversible status consolidation.

The existing export field names remain stable: `resolved_at` and `resolved_by_id` identify the latest proposed solution; `closed_at` identifies final closure. `latest_resolution_seconds` measures time to that proposal on Solution Given or finished cases. `reopen_count` includes historical reopen events and new Not solved events; it does not mean a finished case was reopened. Current status values are `pending_support`, `pending_customer`, `waiting_third_party`, `solution_given`, `closed`, and `closed_without_response`.

Incoming email uses the same customer-reply rules. Email for finished cases enters review; staff can create a new ticket. Customer confirmation uses the portal button, not an interpretation of email text.
