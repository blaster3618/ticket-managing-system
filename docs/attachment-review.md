# Case attachments and retention review

Reviewed the browser picker, rich-text composer, message routes, attachment service, private storage, scanning, preview/download permissions, and cleanup. Updated the existing Django/native-JavaScript flow without adding a second uploader or new dependencies.

## Findings and changes

- Attachments were listed separately from their messages, and upload controls repeated inside collapsed sections. Message files now appear beside their owning message, case files have a separate section, and reply/note drop zones stay visible. Internal-note files keep staff-only permissions.
- A saved message followed by a rejected file could redirect away from selected files. Upload responses now identify failed file indexes and the original message. The browser retains failed files and retries the attachment route, avoiding duplicate messages and already-saved files.
- Browser validation now checks extension, file size, batch size, and count before sending. Server content validation, quotas, private storage, and malware scanning remain authoritative.
- Progress distinguishes queued files, transmission, scanning/saving, and retryable failures. The editor is temporarily read-only while sending. Timeouts and network failures keep the draft and advise checking the saved case before retrying.
- Private files remain unavailable unless scanning succeeds. Scanner failures use Retry scan; rejected or storage-failed files can be replaced. A scan finishing after case deletion now removes its orphaned file.
- Archive is separate from ticket status. Staff/admin can archive or restore; archived cases are read-only, absent from staff active queues, and readable by their customer. Admin deletion requires the exact reference and current version; related records are deleted transactionally, and private files are removed after commit. Failed file cleanup is logged and retried by the existing orphan cleanup command.

## Deliberate boundaries

Scanning remains synchronous with the existing timeout and fail-closed behavior. Large deployments can move scanning to a background worker when request latency requires it. An interrupted connection cannot establish whether a save committed; the interface explicitly asks users to check before retrying. Full request idempotency remains a future improvement. No existing user cases were deleted during validation; permanent deletion was tested on isolated test cases.
