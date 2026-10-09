# Stage 7 — email

The portal supports SMTP sending and IMAP receiving over verified TLS, with password/app-password or externally maintained XOAUTH2 access tokens. It is not tied to Gmail or Outlook. A provider must permit these protocols for the selected mailbox; API-only mail services need a separate adapter. Automatic OAuth consent/token renewal is not included.

Email is disabled by default. No external mailbox has been connected or tested. Existing accounts, cases and portal uploads continue to work without email.

## What users see

- **Forgot password?** requests a one-hour, single-use reset link. The response is identical for unknown, inactive and duplicate addresses; requests are limited to five per address and source IP per 15 minutes. Resetting verifies control of that account email. Changing a password invalidates existing reset tokens.
- **Settings → Profile → Email notifications** verifies a saved account email. The recipient must be a unique active account. Editable case contact fields never select email recipients.
- Ticket creation queues an acknowledgement for a verified requester. Verifying later also queues one acknowledgement for each still-active case. Public support replies are emailed; customer replies and internal notes do not trigger another acknowledgement. Email contains only public text and an authenticated portal link to files.
- **Settings → Email** lets Staff/Admin review incoming mail and inspect recent case deliveries. Admin also sees connection settings, reset/verification delivery status and confirmed retries. Credentials and reset tokens never appear in this screen.

## Configure the mailbox

Use one dedicated support mailbox or folder, not a personal inbox. Set the variables in `.env.example` in the process environment; Django does not parse `.env` files. On this configured Windows machine, `start-local.ps1` also loads an optional ignored `.local/mail-env.ps1` from the **main project folder**. It should contain PowerShell environment assignments, for example:

```powershell
$env:PORTAL_MAIL_ENABLED = '1'
$env:PORTAL_BASE_URL = 'http://127.0.0.1:8000' # Local debug only; HTTPS for a shared pilot.
$env:MAIL_FROM = 'support@your-domain.example'
$env:MAIL_SMTP_HOST = 'smtp.your-provider.example'
$env:MAIL_SMTP_PORT = '587'
$env:MAIL_SMTP_SECURITY = 'starttls' # Or ssl, normally port 465.
$env:MAIL_SMTP_USER = 'support@your-domain.example'
$env:MAIL_SMTP_PASSWORD = '<set locally; never commit>'
$env:MAIL_IMAP_HOST = 'imap.your-provider.example'
$env:MAIL_IMAP_PORT = '993'
$env:MAIL_IMAP_SECURITY = 'ssl' # STARTTLS is also supported.
$env:MAIL_IMAP_USER = 'support@your-domain.example'
$env:MAIL_IMAP_PASSWORD = '<set locally; never commit>'
$env:MAIL_IMAP_FOLDER = 'INBOX'
$env:MAIL_TRUSTED_AUTHSERV = '' # Review only until the gateway is confirmed.
```

Passwords/app-passwords must be permitted by the provider. To use XOAUTH2, supply `MAIL_SMTP_OAUTH2_TOKEN` and/or `MAIL_IMAP_OAUTH2_TOKEN` with the corresponding username instead; a separate provider-specific process must refresh tokens and restart the worker. Never disable certificate validation. Revoke credentials with the provider when disconnecting, set `PORTAL_MAIL_ENABLED=0`, and restart the web/worker processes.

Use an HTTPS `PORTAL_BASE_URL` that recipients can reach for any shared deployment. Links use this fixed origin, never an incoming Host header. `http://localhost` or `http://127.0.0.1` works only with DEBUG enabled and only on this machine.

## Run the worker

After migration and configuration, start the portal normally. In a second terminal in the main project:

```powershell
powershell -File .\start-local.ps1 -MailWorker
```

It checks configured case deadlines and clears expired credential messages even with email disabled, and polls and sends enabled mail every 60 seconds; Ctrl+C stops it. Other hosts can run `python manage.py process_mail` once from their scheduler, or `python manage.py process_mail --interval 60` as a supervised service. Overlapping runs are prevented with a PostgreSQL advisory lock. Restart both web and worker after changing configuration. Local terminals are not unattended service scheduling.

**First connection sets a cutover boundary:** existing messages are skipped. After the first successful check, send a new test email. The worker checks UIDVALIDITY and UIDs, reads with BODY.PEEK, and never marks messages read or deletes them. A mailbox UIDVALIDITY reset causes reinspection; stored Message-IDs suppress repeated intake. The maximum complete incoming MIME message is 10 MB, including encoding; larger messages enter review with instructions to handle them in the mailbox.

## Incoming mail and review

For automatic intake, a message must come from one active, verified Customer with a configured name/company. Its receiving gateway must provide a trusted DMARC pass for that From domain. Set `MAIL_TRUSTED_AUTHSERV` only after the mailbox administrator confirms the exact Authentication-Results authority and that the gateway removes forged copies. With this unset, receipt still works but all human mail requires staff review. Unrecognized authentication formats also go to review.

Stored In-Reply-To/References connect replies to the same requester's active case. A subject containing a ticket number cannot authorize access. Replies to archived/finished cases require review. An archived case can be restored; a finished case requires a new ticket. New authenticated customer mail creates a Normal-priority case under General / Not sure. Unknown senders, ambiguous addresses, unmatched threads and invalid attachments need staff review. No account is automatically provisioned.

Staff verify identity independently, select an active customer and optionally their active case, and confirm before acceptance. They can shorten a long message or explicitly omit attachments and handle the originals in the mailbox. Original text, including quoted history, is retained; no heuristic silently removes parts of the customer's message. HTML is converted to text; review never renders remote images or HTML.

Attachments use the portal's existing type, size, quota and malware checks. Failed scans remain unavailable and can be retried from the case. Invalid formats keep the email in review. Auto-responses, bounces, mailing lists and mail from the support address are ignored to avoid loops. Bounce classification is visible in Incoming → Ignored; SMTP acceptance does not prove delivery to a person's inbox.

## Delivery and recovery

Case writes and outbox rows commit together; network operations run only in the worker. SMTP failures retry with increasing delay up to five attempts. A disconnect during sending or a crashed send is marked **Uncertain** and is not resent automatically. Admin must check the receiving mailbox/server logs before confirming a retry; SMTP cannot guarantee exactly-once delivery. Message-ID stays stable across retries. Expired reset/verification messages are cancelled and their token-bearing bodies cleared.

Incoming source MIME is stored in PostgreSQL and covered by the existing encrypted backup procedure. Processed sources/text are cleared after 30 days by the running worker; unresolved review items remain until handled. Message identifiers remain for deduplication. Permanently deleting a case clears its associated inbound content and outgoing records while preserving an intake tombstone to prevent the old email recreating it. The original mailbox copy is never deleted by the portal. Take database/private-file backups before migrations; protect backups and mailbox data under your retention policy.

## Acceptance

Automated checks cover transaction rollback, public/internal separation, verification/reset tokens, throttling, wrong senders, forged subject numbers, review permissions, MIME files, TLS requirements, duplicate intake, transient/uncertain delivery and UID polling. See `python manage.py test mail_integration --noinput` and the full regression suite.

Live acceptance remains pending: configure an authorised mailbox, verify an account email, request/reset a password, create a case, receive its acknowledgement, send a public staff reply, reply by email and confirm it appears once, then send a new customer email with a safe attachment. Repeat with an unknown sender, a revoked credential and the chosen gateway's actual authentication headers. Keep the worker running and inspect Settings → Email after each step.

References: [Django authentication](https://docs.djangoproject.com/en/5.2/topics/auth/default/), [Python SMTP](https://docs.python.org/3/library/smtplib.html), [Python IMAP](https://docs.python.org/3/library/imaplib.html).

## New account emails
Django admin Add user requires username, company and email; the role defaults to Customer. A random initial password is set immediately and shown once on the account-created page, so the admin can share access even when email is unavailable. The user must change it at first login and can complete their profile in Settings.

The same credentials are queued for email. If SMTP is configured and enabled before the seven-day expiry, the running `process_mail` worker sends them automatically. A password change before delivery cancels the outdated welcome email. The running worker erases the queued credential body after successful delivery or expiry, including while email is disabled. Expiry does not disable the account; an admin can set a replacement password if the initial one was not shared.

Later, users can change their password while signed in or use email password reset. If email is unavailable, an admin can open the user's password change link in Django admin and set a new password; the user must change that password at their next login. Existing accounts are not automatically sent new credentials.
