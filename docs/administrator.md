# Administrator guide

[First installation](../README.md#set-up-a-new-portal) · [Support workflow](support.md) · [Backup and recovery](maintenance.md#backups)

For a new host, [choose an installation](../README.md#set-up-a-new-portal). Sign in with the first administrator account, set a new password when prompted and open **Settings → Administration → Accounts, roles and groups** or `/admin/`. Give routine case handlers the **Staff** role.

## 1. Create the customer group and companies

1. In Django administration, use **Accounts → Groups → Add group**. Groups under **Authentication and Authorization** control permissions and serve a different purpose.
2. Enter a unique group name, such as **Northstar Group**. Optionally upload a shared group logo in PNG, JPEG or WebP format, up to 5 MB and 16 million pixels. Click **Save and continue editing**.
3. In **Companies**, the portal has created an active row marked **Is parent**. You can rename it to **Northstar Holdings** without changing **Northstar Group**. The parent must stay active and cannot be moved or deleted separately.
4. Choose **Add another Company** for each subsidiary, for example **Northstar Trading**. Leave **Active** checked and save. Company names must be unique within the group, including inactive entries. Capitalisation and spaces at either end do not distinguish names.

In **Accounts → Groups**, select either total column heading to sort the list.

- **Total companies** counts the parent and all subsidiaries, including inactive ones. A group with only its parent shows **1**.
- **Total users** counts all accounts currently assigned to the group, including inactive accounts. Select the number to open the filtered **Users** list. Choose **Active → Yes** to see only active accounts.

To retire a subsidiary, clear **Active**. It disappears from new selections while previous cases retain their submitted details. The protected parent remains available even if there are no active subsidiaries.

### Archive, restore or delete a group

Open **Accounts → Groups**. In the **Active** column, a green check means active and a red cross means archived. Use the **Action** link to archive or restore a group. For several groups, select the rows, choose an action and click **Go**. Review the names before confirming.

| Action | When to use it | Result |
| --- | --- | --- |
| **Archive group** | You need to stop new work for a group and retain its history. | The group and its companies disappear from new case and account assignment choices. Accounts remain active. Existing access, cases, replies, attachments and permissions stay in place. |
| **Restore group** | You want to resume work. Filter by **Active → No** to find the group. | The group and its active companies become available again. Inactive subsidiaries stay inactive. |
| **Delete** | The group is unused. Open it and choose **Delete**, or choose **Delete selected groups** from the list. | Confirming permanently removes the group, its logo and all its companies. Django blocks the entire selection if any group has an assigned account, a saved account permission or a case, including a closed or archived case. |

If an assigned customer needs to open a new case, restore the group or change their assignment in **Settings → Customer groups**. To prevent sign-in, deactivate the individual account.

## 2. Configure email before inviting users

Go to **Settings → Communications → Email → Edit email configuration**. Get the mailbox settings from your email administrator. Fields marked with an asterisk are required.

1. Select **Enable automatic email**. Enter an authorised **Sending address** and the **Portal address** users can reach. Use HTTPS for shared links. A loopback HTTP address in the local pilot works only on the host. If you only have a LAN HTTP address, arrange HTTPS before relying on shared email links.
2. Set **Support notification address** for alerts about cases without an owner.
3. Under **Outgoing mail (SMTP)**, enter the provider's hostname, port and security mode. For authenticated sending, enter the username and either a password or OAuth access token. Re-enter the credential after changing the hostname or username.
4. For inbox review or Sent copies, enter the IMAP server, port, security, credentials and exact mailbox folder names. Leave the server hostname blank to keep that connection disabled. Existing messages are skipped during initial synchronisation.
5. Choose **Save email configuration**. Verify delivery with a designated test account before onboarding customers. Check both the mailbox and the delivery list.

The running worker checks the queue about every 30 seconds. **Sent** indicates acceptance by the mail server. Inbox delivery may take longer. Under **Failed or uncertain**, confirm whether the provider already accepted a message before choosing **Retry delivery**. Retrying a Sent-folder copy is separate and does not resend the message.

## 3. Add and maintain accounts

1. In **Accounts → Users → Add user**, fill in **Username**, **First name**, **Group** and **Email**. Confirm the address with the intended user.
2. Expand **Account role**. Choose **Customer** for a requester, **Staff** for the support team or **Admin** for a trusted administrator. Save.
3. The generated password appears once. When email is enabled, the portal queues login details for the new user and skips the Sent-folder copy. If email is unavailable, share the temporary password securely. At first sign-in, the user enters the temporary password again and sets a new password of at least eight characters.
4. Use **Settings → Customer groups** to move a customer. Select the customer and **Assigned group**, then **Save assigned group**. Only administrators can do this. It changes the available companies and group summaries. Previous cases keep their group, company and requester.
5. When someone leaves, clear **Active** on their account. Check **Unassigned** for work that needs a new owner.

## 4. Set operating policies

Under **Settings → System configuration**, review **Categories**, **Functional modules**, **Session timeout** and **Upload and storage policies**. Ensure at least one active category and module are available. Check file types and size limits before inviting customers.

In **Case lifecycle**, enter calendar days or hours. The fields stay in sync. For a seven-day confirmation period, enter 7 days or 168 hours and set reminders to 3 and 1 days before closure. Enter 0 to disable a reminder. Clear both duration fields to disable automatic closure.

Check **Cases affected** before **Save policy**. **Expected closure** previews a new proposal. Existing cases use their original proposal time, so reducing the period could close overdue cases on the next worker check. Confirm that a customer reply cancels the deadline.

## 5. Verify and maintain the installation

- Test one customer submission, staff reply and customer confirmation. Check another customer sees only an authorised summary. Test an attachment and a notification using non-sensitive data.
- Review **Settings → Audit & reports → Activity log**. Limit **Data exports** to authorised people. Prefer **Archive case** when retaining records. **Permanently delete** irreversibly removes the case, conversation, events and files after reference confirmation.
- Open **Settings → Administration → Database and backups**. Check the database name, size, case and user counts, and the date of the newest verified backup. **Back up now** saves an encrypted copy on the host. **Download** saves a copy you can keep off the host. Secure the matching recovery key separately.
- Before restoring, read [Restore through the portal](maintenance.md#restore-through-the-portal). Restoring replaces active records, signs everyone out and switches off email. Test recovery periodically on an isolated installation.
- Before any update, follow the [maintenance checklist](maintenance.md#updates) and [migration checks](developer.md#upgrade-an-existing-database). Never share account passwords, private keys or mail configuration in a case.
