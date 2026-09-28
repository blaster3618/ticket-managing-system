# Implementation status — stages 1–3

Completed 2026-09-28 on branch `codex/support-stages-1-3`. Stages 4–7 are not implemented.

## Delivery

| Stage | Result | Evidence |
|---|---|---|
| 1 | Provisioned accounts, company profiles, sign-in, mandatory first password change, administrator restrictions and Variant A shell | Six account tests and real customer/support sign-in in Edge |
| 2 | Structured ticket submission, scoped lists/detail/search, staff submission on behalf, three description tabs, component settings and audit records | Nine creation/settings tests; browser checks for submission, keyboard tabs, retained text, 390px layout and JavaScript-disabled operation |
| 3 | Atomic claims, collaborative classification, private priority, owner/admin handover, deactivation release and readable history | Workflow/privacy/rollback/admin tests and real PostgreSQL concurrency checks; browser flow with two staff accounts and one requester |

## Final verification

- `python manage.py test --noinput`: 31 tests passed on PostgreSQL 17.11.
- `python manage.py check`: no issues.
- `python manage.py makemigrations --check --dry-run`: no migration drift.
- `node prototype/check.cjs`: both existing prototype suites passed. These do not validate deferred production functionality.
- Real Edge workflow: staff A claims, staff B changes classification/private priority, A hands over to B, requester sees only public data.

## Independent review and fixes

A fresh reviewer inspected the full branch against stages 1–3. Both Important findings were fixed:

1. Reciprocal staff-created tickets could deadlock through requester row locks and deferred author foreign-key checks. A two-connection PostgreSQL test reproduced `deadlock detected`; locking actor/requester rows in ascending ID order makes all twelve simultaneous submissions succeed.
2. Activity history exposed machine names and raw IDs instead of explaining changes. It now displays human-readable summaries, stores owner/classification labels alongside stable IDs, and retains those labels after later renames. The handover-history regression failed before the fix and passed afterward; public history is also checked.

No review findings remain deferred within stages 1–3.

## Execution decisions and boundaries

- Used PowerShell/Python bookkeeping in the isolated worktree instead of Bash task helpers, which expect Task headings. The plan checklist and this committed record preserve the evidence; automatic helper completion gates were not used.
- Attachment upload and conversation controls remain in stage 4. Current pages state that these are unavailable; this build is not ready for production launch.
- An existing inactive category/component may be retained while staff changes the other classification. Selecting another inactive choice is rejected. Retired labels need explicit replacement when that is desired.
- Account deactivation releases active ownership. Removing only the Support group is a separate administrative action; reassign those cases explicitly. Completed cases retain historical owners.
- Component settings serialize writes to protect uniqueness and the fallback. They do not have ticket-style stale-form detection; the most recent submitted settings overwrite earlier values.
- Full lifecycle/response tracking, advanced queue views, reporting, launch protections, recovery and mail retain their planned later stages. None is implicitly accepted by the stage 1–3 tests.

## Local preview

The current session runs the development server on `http://127.0.0.1:8000/` and a password-protected PostgreSQL instance bound to localhost port 55439. Its data, environment, binaries and demo credentials are in ignored `.local/`; none is committed. `.local/demo-credentials.json` contains local-only customer, support and teammate sign-ins. Do not reuse them in production.

The reproducible setup for another machine is in README.md and .env.example; local PostgreSQL binaries and demo data are not required project dependencies.
