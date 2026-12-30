# Support guide

[Project home](../README.md) · [All guides](README.md) · [Case lifecycle](case-lifecycle.md) · [Customer guide](customer.md)

Use this guide to take ownership of cases, communicate with customers and keep private work within the support team.

[Queue](#start-your-shift) · [Messages](#reply-or-add-a-private-note) · [New case](#create-a-case-for-a-customer) · [Case management](#manage-existing-work) · [Email and exports](#review-email-and-export-records)

## Start your shift

1. Open **All cases**. Check rows marked **Urgent · Action required** and cases **Awaiting support**. Look in **Unassigned** for new work and **My cases** for cases you own.
2. Search by reference, subject or contact. Use **More filters** to set a creation date range, then choose **Apply filters**. Select a column heading to sort. If a case seems to be missing, try **Clear filters**. Your **entries per page** setting follows you across queues and devices.
3. Open the case and read the latest messages, **Case details** and attachments. Use **Open in a new tab** beside the subject to keep the queue open.
4. Check **Assigned to** before responding. Choose **Claim case** to take responsibility for an unassigned case. Your first public reply on an unassigned case also assigns it to you. Coordinate with the owner if someone else is already handling it.

## Reply or add a private note

Check **Case contact details** before sending. The **Notification To** and **Notification Cc** addresses can receive public text by email and may differ from the requester's current profile. Review the message and any attachments for the intended audience.

| Goal | What to select | Result |
| --- | --- | --- |
| Ask for more information | Under **Public reply**, write the question. Set **Status after reply** to **Request customer response** and choose **Send reply**. | **Awaiting customer** |
| Offer a fix | Under **Public reply**, describe the steps and how to test them. Set **Status after reply** to **Propose a solution** and choose **Send reply**. | **Solution proposed** |
| Record an investigation or handover | Open **Internal note**, add your findings and choose **Add internal note**. | Only support staff and administrators can see the note. The status stays the same. |

Keep staff discussion and private diagnostic material in internal notes. If a file fails after the message is saved, retry only that file on the saved message. See [attachment rules](case-lifecycle.md#attachments-and-retries).

### Follow up on a proposed solution

- Check **Confirmation due** and the latest conversation before sending a reminder. An unanswered proposal can reach **Closed without response** after the configured deadline.
- A customer reply or **Issue not resolved** returns the case to **Awaiting support**. **Confirm resolution** closes it.
- If the customer gives feedback outside the portal, open **Update status**. Choose the matching **Action** and record the customer's confirmation or feedback in **Explanation or next steps**. Review the wording before selecting **Update status**. The explanation appears in the public conversation.

## Create a case for a customer

1. Choose **New case** and select the **Requester**. Verify the customer's identity and contact email.
2. Select **Group**, then **Company requiring support**. Staff can choose any active group. Changing the group resets the company choices. Recheck both selections because customers in the selected group may see a summary.
3. If the correct group is archived, ask an [administrator to restore it](administrator.md#archive-restore-or-delete-a-group). Existing cases still accept replies under the usual rules.
4. Use **Edit details** for case-specific contacts. This leaves the account profile and assigned group intact.
5. Complete **Subject**, **Category**, **Functional module**, **Priority** and **Scenario**. Record the expected and actual results and attach relevant files. Choose **Submit case** and give the customer the reference. See the [example report](customer.md#example-of-a-useful-report).

## Manage existing work

### Correct details or limits

| Task | Steps |
| --- | --- |
| Change case contacts | Open **Case contact details → Edit details**. Verify each recipient, then choose **Save details**. |
| Correct the category or module | Open **Edit classification**, update the selection and choose **Save classification**. |
| Record the team's priority | Open **Internal priority**, record the assessment and reason, then choose **Save internal priority**. Support staff see an alert for urgent cases. |
| Allow a case-specific upload exception | Open **Upload and storage policies** on the case. Check the limits, enter an **Internal reason** and choose **Save case policy**. Use **Restore administrator defaults** when the exception is no longer needed. |

If the portal reports a change by someone else, keep a copy of your draft and reload the case. Check the current owner, status and latest messages before resubmitting.

### Hand over a case

The current owner or an administrator can reassign an active, owned case. For an unassigned case, use **Claim case** first.

1. Open **Reassign** and choose the next owner under **Hand over to**.
2. In **Internal handover note**, include the last test, the outstanding question and the next action.
3. Choose **Reassign case**. Confirm the new name under **Assigned to**.

### Close a duplicate or archive a record

- **Duplicate.** Check the original case first. Open **Close as duplicate** on the extra case and enter the numeric part of the original reference, for example `42` for `TKT-00042`. The link to the original is private. The closing explanation is public, so omit other customers' details. Choose **Close duplicate**.
- **Archive.** Under **Case records**, choose **Archive case** to move a finished case out of the active queues. The record remains readable with its conversation and files. **Restore case** makes it available in the workspace again and preserves the status. A closed case stays closed.

## Review email and export records

### Review incoming email

When inbox review is configured, open **Settings → Communications → Email → Needs review**. Incoming messages wait for a staff decision.

1. Verify the sender and their right to access the case independently. Select the correct **Customer**. Investigate uncertain matches before accepting anything.
2. Choose the matching **Existing case** for a reply. To create a new case, leave this field blank and check **Group** and **Company requiring support**.
3. Review **Message to add** and the files. If you need to handle the original files in the mailbox, select **Accept without attachments**.
4. Confirm that you verified the sender and their access, then choose **Accept email**. Use **Reject email** for unrelated mail. Accepting a message does not verify the account's primary email address.

### Export only what you need

| Export | Steps and scope |
| --- | --- |
| One conversation | Open **Case records → Export conversation**. Under **File format**, select **HTML document** for reading or **JSON data** for processing. Choose **Download transcript**. |
| Matching cases | With report access, choose **Export filtered cases**. The download covers every matching page. Check the filters, group and date range before sharing it. |

**Transcripts include internal notes** and exclude attachment contents. Keep the download within the authorised team.
