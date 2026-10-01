# Support portal operations

## Attachments

Set PRIVATE_ATTACHMENT_ROOT to a private persistent directory. Never map it to static/media URLs. File metadata lives in PostgreSQL; bytes use random keys. Back up both together. Limit the directory to the application service account.

Install a supported ClamAV release and configure CLAMSCAN_PATH and CLAMAV_DATABASE. Run freshclam regularly to update official definitions. The application refuses custom-database scans when daily definitions are older than seven days. Scanner timeouts, absent definitions and errors fail closed. For fast uploads, run the bundled `clamd` service once and set `CLAMDSCAN_PATH` and `CLAMD_CONFIG` in the application environment. The daemon keeps definitions loaded, avoiding a full antivirus startup per file. Copy `docs/clamd.conf.example`, update its DatabaseDirectory to match CLAMAV_DATABASE, and start `clamd --config-file <absolute-config-path>` under the service account; configure it to start with the host in production. Start Django after setting the variables. The client streams each file to that local daemon; leave TCPAddr on loopback and keep AlertEncrypted and AlertExceedsMax enabled. Freshclam updates are picked up by SelfCheck. Keep the scanner and its definition directory under administrator/service-account control.

If the configured daemon is unavailable, uploads remain quarantined as scan-unavailable and can be retried after it restarts. There is no slow automatic fallback and no unscanned download. Without CLAMDSCAN_PATH, the existing standalone clamscan path still works. Each scan times out at 60 seconds; host request timeouts must accommodate the configured number of sequential files (up to 20).

Supported raster images are parsed with Pillow; PDFs with pypdf; text must be UTF-8 without binary control characters or active HTML/SVG content. Encrypted PDFs cannot be inspected and are rejected. Default limits: five files and 50 MB per initial ticket or individual message; 10 MB per file; no whole-case quota. Download requires current ticket/message visibility and approved status, uses attachment disposition, and disables caching and content sniffing.

Ticket/message text is committed before uploads. A failed file never creates another ticket: select it again on the saved case or use the original message's Add files control. Scan unavailable means stored bytes can be rescanned using Retry scan. Rejected bytes are removed. Storage failures require a new upload. The page shows each filename and status; submitted file pickers cannot be restored by browsers after a validation failure.

Run `python manage.py cleanup_attachments` daily. It marks pending records older than 24 hours as scan-unavailable and removes unreferenced/rejected/failed UUID files older than 24 hours. Missing bytes remain unavailable and require a new upload. Recently written files are protected from cleanup. Do not manually remove approved files.

## Stage boundaries

Stage 6 local HTTPS, login throttling and matched encrypted database/file recovery are verified. See [local pilot evidence and runbook](stage6-local-pilot.md). Public hosting, scheduled off-machine backups and human pilot acceptance remain launch gates; local checks do not imply production acceptance.

Sources: [ClamAV scanning](https://docs.clamav.net/manual/Usage/Scanning.html), [definition updates](https://docs.clamav.net/manual/Usage/SignatureManagement.html).

## Reporting

An administrator grants **Can export support reporting datasets** to an active Support user or Support group through Administration. Both role and permission are required. Requester accounts are denied even if that permission is accidentally assigned.

Downloads use fixed allowlisted columns and record actor, dataset, selected filters, selected ticket count and time in tickets_exportevent. This records an authorized export attempt, not confirmation that the browser received every byte. Keep these audit rows with database backups. A report import guide and SQL metric examples are in docs/data-dictionary.md.

## Upload policy administration

Superusers configure defaults in Settings → Upload & Storage Policies. Allowed type groups cover common images, documents, spreadsheets, presentations, text/logs, JSON/XML, archives and audio/video. See the Settings checkboxes for supported extensions. All files remain private and require malware scanning. Configurable ceilings are 100 MB per file, 20 files per submission/message, 500 MB per submission/message and 10,240 MB per case. A case quota of 0 is unlimited. Configure host/proxy body-size limits and request timeouts to suit the selected limits; the Django parser accepts at most 20 files per request.

Staff can save a complete policy override for an individual case, with an internal reason. Later default changes do not alter that override; Restore admin defaults removes it. Version checks reject stale policy forms. Default changes are recorded in configuration events; case changes are internal case events and do not change public activity timestamps.

Case storage includes public and internal files, including pending or unavailable scans. Rejected and storage-failed files do not consume quotas. Lowering limits retains existing files and blocks further uploads that exceed the new policy. Quotas are checked while holding the case lock so concurrent uploads cannot overrun them. These controls do not configure deletion or retention.

MB means 1,000,000 bytes throughout policy enforcement; existing numerical settings are retained and existing files are never deleted by this conversion. Office ZIP containers are checked for the expected document entries; archive metadata is limited to 10,000 entries and 500 MB uncompressed. Legacy Office and media files undergo signature checks before scanning. Executables and active HTML/SVG are not accepted. Encrypted containers and files exceeding scanner inspection limits are rejected using ClamAV’s [encrypted/limit alerts](https://docs.clamav.net/manual/Usage/Scanning.html). Scanner failure keeps bytes unavailable for download. File type checks are not a substitute for scanning.

Upload progress measures the browser transfer, then switches to an indeterminate scanning/saving state. The final page shows each file’s actual result. If the connection breaks, check the case before retrying; text or some files may already have been saved. No automatic retry creates duplicate tickets or messages.
