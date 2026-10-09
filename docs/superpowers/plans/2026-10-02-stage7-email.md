# Stage 7: provider-neutral email

> **Current implementation (9 October 2026):** The provider-neutral mail code is implemented locally; an external mailbox is still unconfigured. Admins create customer accounts with username, company, and email. Django admin shows a generated initial password once so access can be shared even without email. A welcome message containing the same credentials is queued for delivery when sending is configured; the user must change the password on first login. Later password-reset emails use one-time links, and admins can set a replacement password if mail is unavailable. See the [current email guide](../../stage7-email.md) for operation and limitations.

User scope: password reset by email, automatic acknowledgement/public support replies, automatic receipt; replace the original Gmail/Outlook-only plan. Continue in the main project checkout. Mailbox selection is pending; implement and verify locally without sending external mail.

## Delivery contract

- One support mailbox, SMTP sending and IMAP polling over verified TLS. Password/app-password and externally supplied XOAUTH2 token authentication. Providers without these protocols need a later API adapter; no claim that every tenant permits standard protocols.
- Password reset uses Django single-use tokens, a fixed configured portal URL, generic confirmation, and database-backed request throttling. Reset messages use links; the initial welcome message contains a generated temporary password as described above. Address verification in Profile keeps case content from being mailed to an unproven address. Duplicate account email addresses are never automatically matched.
- Ticket creation queues one acknowledgement; public staff messages queue one reply to the verified requester account address. Internal notes, private priority, and internal attachments are excluded. Files remain protected portal links, not email attachments. Queueing occurs within ticket transactions. Sending is outside web requests.
- Database outbox has stable Message-ID, deduplication key, pending/sent/failed/uncertain states and bounded retry. SMTP ambiguity cannot guarantee exactly-once delivery: uncertain sends require administrator review instead of blind resend. Store no mailbox credentials in database or Git.
- IMAP uses UIDVALIDITY+UID and Message-ID deduplication, bounded message size, BODY.PEEK, and never deletes mailbox mail. New messages create tickets only for one active, verified customer with configured identity/company and trusted gateway sender-authentication evidence; unknown/ambiguous messages enter staff review. Thread replies require a stored message reference and the same verified requester. A subject ticket number alone does not authorize a reply.
- Trusted Authentication-Results must come from an explicitly configured receiving gateway that strips forged copies. With no trusted gateway configured, incoming messages are review-only. Ignore automatic mail, bounces, mailing lists, and self-originated mail to avoid loops.
- Staff review shows escaped text and reasons, supports explicit identity-checked acceptance or rejection, and reuses case permissions, private file validation, quotas and malware scanning. Raw MIME is bounded and stored in PostgreSQL so encrypted DB backups cover it. No raw HTML execution or remote images.
- Scheduled `process_mail` command sends pending mail and polls the inbox; a local worker can repeat it. Separate admin connection status and staff review/delivery screen under Settings. Existing portal works with email disabled or temporarily unavailable.

## Implementation sequence

1. Add mail models/configuration and tests for transactional outbox, privacy and deduplication. Reuse installed Django and Python stdlib.
2. Add password reset/address verification, rate limits and neutral templates; test invalid/expired/reused tokens, duplicate addresses and forged host headers.
3. Add SMTP dispatcher and IMAP intake through existing ticket/attachment workflows; test loop suppression, trust checks, forged subjects, duplicate polling, malformed files and provider failures.
4. Add role-scoped Settings UI, local worker/runbook and safe configuration examples. Preserve three roles and current visual style.
5. Run PostgreSQL regression suite, migration checks, local SMTP/IMAP transport checks and browser checks. Back up before applying migrations. Commit/push only relevant files; preserve the user's staged data-dictionary changes.

## Acceptance limits

Live mailbox credentials, provider authentication policy and reachable portal URL must be supplied/configured before external acceptance. Local reset links work only on this computer. External pilot acceptance includes reset mail, acknowledgement, public reply and one incoming reply/new ticket. Hosting and unattended mail-worker scheduling remain deployment decisions.

Sources: [Django auth](https://docs.djangoproject.com/en/5.2/topics/auth/default/), [SMTP](https://docs.python.org/3.12/library/smtplib.html), [IMAP](https://docs.python.org/3.12/library/imaplib.html).
