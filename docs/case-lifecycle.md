# Case lifecycle

[Project home](../README.md) · [All guides](README.md) · [Customer guide](customer.md) · [Support guide](support.md)

Use this reference to check whose turn it is, what changes a case's status and who can see its history.

## Status and next action

A new case starts in **Awaiting support**. Claiming a case, reassigning it, correcting its classification, changing priority or adding an internal note leaves its status unchanged.

| Event | Resulting status | Who acts next |
| --- | --- | --- |
| A customer or staff member submits a case | **Awaiting support** | Support reviews the problem. |
| Support selects **Request customer response** | **Awaiting customer** | The customer answers the question. |
| Support selects **Return to support** | **Awaiting support** | Support resumes work. |
| The customer replies, with or without attachments | **Awaiting support** | Support reviews the reply. Any pending solution deadline is cancelled. |
| Support selects **Propose a solution** | **Solution proposed** | The customer tests the fix. |
| The customer selects **Issue not resolved** or replies to the proposal | **Awaiting support** | Support investigates again. |
| The customer selects **Confirm resolution** | **Closed** | No further action on this case. |
| Support [closes a duplicate](support.md#close-a-duplicate-or-archive-a-record) | **Closed** | Support continues work on the original case as needed. |
| A solution deadline passes without a response and the portal processes the expiry | **Closed without response** | No further action on this case. |

The **Waiting** queue includes **Awaiting support** and **Awaiting customer**. Older **Awaiting third party** cases can also appear there. You can still read them and move them to a supported status. The portal no longer offers **Awaiting third party** for new transitions.

## Replies, deadlines and closure

When sending a public reply, support must choose **Request customer response** or **Propose a solution** under **Status after reply**. An internal note stays private to support staff and administrators.

A proposed solution starts the [confirmation period](administrator.md#set-the-solution-confirmation-period) if the administrator has enabled one. Check **Confirmation due** on the case. A customer reply cancels the deadline. If time is short, reply in the portal because [incoming email waits for staff review](support.md#review-incoming-email).

**Closed** and **Closed without response** are final. For further work, open a new case and include the previous reference. Archiving moves a case out of active queues and makes it read-only. Restoring it preserves the status, conversation and files. Restoring a closed case leaves it closed.

## Attachments and retries

Attach files when creating a case, sending a reply or adding an internal note. There is no standalone upload action.

If a file fails, check whether the case or message was saved. When it was saved, retry the failed file on that submission. This avoids a second message, status change or notification. For a file type or size problem, check the limits shown on the form or ask support to [review the case's upload policy](support.md#correct-details-or-limits).

## Groups and companies

Each case links to a group and a company in that group. Each group has one active parent company. An [administrator](administrator.md#1-create-the-customer-group-and-companies) can rename the parent independently and add or retire subsidiaries. The parent cannot be deactivated, moved or deleted separately. Company names must be unique within a group, ignoring capitalisation and spaces at either end.

### Choose the company for a new case

| Who creates the case | What they can choose |
| --- | --- |
| Customer | **Group** is fixed to the customer's assignment. **Company requiring support** defaults to the parent and lists each active company once. |
| Support staff, including during email review | Staff can choose any active group on the customer's behalf. Changing the group refreshes the company choices. Check the company again before submitting. |

### Check visibility and history

- **Group summaries.** A customer can see authorised summaries for the assigned group and open their own cases. A summary or an email address in **To** or **Cc** gives no additional access to another customer's conversation or files.
- **Account moves.** A new group assignment changes available summaries and new submission choices. Customers keep access to their own historical cases. Replies retain the original group and company links.
- **Archived groups.** [Archiving a group](administrator.md#archive-restore-or-delete-a-group) stops new submissions for that group. Existing cases keep their status, access rules and reply options. A group with any case history cannot be deleted.
- **Company changes.** Renaming or retiring a company preserves the labels submitted on existing cases. Older cases without a company link now reference the group's parent and retain their original labels.

For reporting fields, see the [data dictionary](data-dictionary.md). For checks after a database upgrade, see the [migration guide](developer.md#upgrade-an-existing-database).
