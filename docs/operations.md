# Support portal operations

## Attachments

Set PRIVATE_ATTACHMENT_ROOT to a private persistent directory. Never map it to static/media URLs. File metadata lives in PostgreSQL; bytes use random keys. Back up both together. Limit the directory to the application service account.

Install a supported ClamAV release and configure CLAMSCAN_PATH and CLAMAV_DATABASE. Run freshclam regularly to update official definitions. The application refuses custom-database scans when daily definitions are older than seven days. Scanner timeouts, absent definitions and errors fail closed. Each synchronous scan times out at 60 seconds; host request timeouts must accommodate five sequential files. A worker-based scanner is appropriate if scan latency/volume becomes a problem.

PNG/JPEG files are parsed with Pillow; PDFs with pypdf; text must be UTF-8 without binary control characters or active HTML/SVG content. Encrypted PDFs cannot be inspected and are rejected. Limits: five files and 50 MiB per initial ticket or individual message; 10 MiB per file. Download requires current ticket/message visibility and approved status, uses attachment disposition, and disables caching and content sniffing.

Ticket/message text is committed before uploads. A failed file never creates another ticket: select it again on the saved case or use the original message's Add files control. Scan unavailable means stored bytes can be rescanned using Retry scan. Rejected bytes are removed. Storage failures require a new upload. The page shows each filename and status; submitted file pickers cannot be restored by browsers after a validation failure.

Run `python manage.py cleanup_attachments` daily. It marks pending records older than 24 hours as scan-unavailable and removes unreferenced/rejected/failed UUID files older than 24 hours. Missing bytes remain unavailable and require a new upload. Recently written files are protected from cleanup. Do not manually remove approved files.

## Stage boundaries

Stage 6 still owns HTTPS, host login throttling, production secret/backup configuration, a complete database-plus-file restore test, and pilot acceptance. No production readiness is implied by local checks.

Sources: [ClamAV scanning](https://docs.clamav.net/manual/Usage/Scanning.html), [definition updates](https://docs.clamav.net/manual/Usage/SignatureManagement.html).

## Reporting

An administrator grants **Can export support reporting datasets** to an active Support user or Support group through Administration. Both role and permission are required. Requester accounts are denied even if that permission is accidentally assigned.

Downloads use fixed allowlisted columns and record actor, dataset, selected filters, selected ticket count and time in tickets_exportevent. This records an authorized export attempt, not confirmation that the browser received every byte. Keep these audit rows with database backups. A report import guide and SQL metric examples are in docs/data-dictionary.md.
