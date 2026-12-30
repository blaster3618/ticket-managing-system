# Administrator guide

[Project home](../README.md) · [All guides](README.md) · [Support guide](support.md) · [Maintenance](maintenance.md)

Use this guide to set up customer access, decide how the portal handles cases and check that records can be recovered.

[Groups](#1-create-the-customer-group-and-companies) · [Email](#2-configure-email-before-inviting-users) · [Accounts](#3-add-and-maintain-accounts) · [Policies](#4-set-operating-policies) · [Checks](#5-verify-and-maintain-the-installation)

On a new host, [set up the portal](../README.md#set-up-a-new-portal) first. Sign in with the first administrator account and change the password when prompted. Open **Settings → People & access → Accounts, roles and groups** or visit `/admin/` on your portal to reach Django administration.

## Find a setting

Choose a section across the top of **Settings** or use the section menu on a narrow screen. **Search settings** looks across all sections available to your account. Clear the search to return to the selected section. You can bookmark a section, for example `/settings/#cases`.

| Section | Tasks |
| --- | --- |
| People & access | Create accounts and groups, move customers between groups, set the idle session timeout |
| Cases | Manage categories, functional modules, solution reminders, automatic closure and file limits |
| Workspace | Set the default logo, configure email and review delivery |
| System | Check the database, manage backups and review software updates |
| Audit & reports | Review activity and export data |
| Personal | Edit your own profile and password |

Staff can manage categories and modules, review email and edit their own details. **Data exports** also requires export permission. Customers see only **Personal**. For the older Windows preview, see the [Build 31 navigation note](../README.md#check-your-first-case).

## 1. Create the customer group and companies

A group controls which organisation summaries a customer can see. Each case also names the company that needs support.

1. In Django administration, choose **Accounts → Groups → Add group**. The separate **Groups** list under **Authentication and Authorization** controls permissions.
2. Enter a unique name such as **Northstar Group**. You can upload a shared PNG, JPEG or WebP logo up to 5 MB and 16 million pixels. Select **Save and continue editing**.
3. Under **Companies**, find the active row marked **Is parent**. The portal creates this company automatically. You can rename it **Northstar Holdings** and keep the group name **Northstar Group**. The parent must stay active and cannot be moved or deleted separately.
4. Choose **Add another Company** for each subsidiary, such as **Northstar Trading**. Leave **Active** checked and save. Company names must be unique within the group, including inactive entries. Capitalisation and spaces at either end do not distinguish names.

### Set the default portal logo

1. As an administrator, open **Settings → Workspace → Default portal logo**.
2. Choose a PNG, JPEG or WebP file up to 5 MB and 16 million pixels. Select **Save logo**. The page shows the saved image.
3. Check the sidebar with two accounts. A group with its own photo keeps that photo. All other groups and users without a group see the default on their next page load.

Use **Replace logo** to change it or **Remove default logo** to show **Ticket Support** in the sidebar. Both actions leave group photos, email templates and the light and dark themes unchanged. Keep the original image for [host recovery](maintenance.md#backups).

### Check membership and retire a subsidiary

In **Accounts → Groups**, select either total column heading to sort the list.

| Column | What the count includes |
| --- | --- |
| **Total companies** | The parent and every subsidiary, including inactive ones. A group with only its parent shows **1**. |
| **Total users** | All assigned accounts, including inactive ones. Select the number to open the filtered **Users** list. Choose **Active → Yes** to see only active accounts. |

To retire a subsidiary, clear **Active** on its company row and save. It disappears from new selections. Existing cases keep the submitted details, and the parent stays available even if all subsidiaries are inactive.

### Archive, restore or delete a group

Open **Accounts → Groups**. In the **Active** column, a green check means active and a red cross means archived. Use the **Action** link for one group. For several groups, select the rows, choose the action and select **Go**. Review the names before confirming.

| Action | When to use it | Effect |
| --- | --- | --- |
| **Archive group** | Stop new work and retain history. | The group and companies disappear from new case and account assignment choices. Accounts stay active. Access, existing cases, replies, attachments and permissions stay in place. |
| **Restore group** | Resume work. Find archived groups with **Active → No**. | The group and active companies become available again. Inactive subsidiaries stay inactive. |
| **Delete** or **Delete selected groups** | Remove an unused group. Open the group for **Delete** or use the list for a selection. | Confirmation permanently removes the group, logo and all its companies. Django blocks the entire selection if any group has an assigned account, a saved account permission or any case, including a closed or archived case. |

If a customer needs to submit a new case, restore the group or [change their assignment](#move-or-deactivate-an-account). To prevent sign-in, deactivate the individual account.

## 2. Configure email before inviting users

Email is optional. If you plan to send invitations manually, [create the accounts](#3-add-and-maintain-accounts) and arrange a secure way to share temporary passwords. You can enable email later.

### Connect and test a mailbox

Get the mailbox settings from your email administrator. Open **Settings → Workspace → Email → Edit email configuration**. Fields marked with an asterisk are required.

1. Select **Enable automatic email**. Enter an authorised **Sending address** and a **Portal address** that recipients can reach. Use HTTPS for shared links. A loopback HTTP address works only on the host. If you have only a LAN HTTP address, arrange HTTPS before relying on shared email links.
2. Set **Support notification address** for alerts about cases without an owner.
3. Under **Outgoing mail (SMTP)**, enter the provider's hostname, port and security mode. For authenticated sending, provide the username and either a password or an OAuth access token. Re-enter the credential after changing the hostname or username.
4. Under **Incoming mail and Sent copies (optional)**, enter the IMAP server, port, security, credentials and exact mailbox folder names. Use **Additional support inbox (optional)** for a second mailbox. Leave a server hostname blank to keep that connection disabled. Initial synchronisation skips existing messages. Leave **Trusted authentication server** blank unless your mail administrator supplies a value.
5. Choose **Save email configuration**. Use a designated test account before inviting customers. Check both the delivery list and the recipient's mailbox. If you enabled incoming mail, test [staff review](support.md#review-incoming-email) with a new message.

### Check delivery and retries

The running worker checks the queue about every 30 seconds. Review **Worker and mailbox health** if messages stop moving.

| What you see | What to do |
| --- | --- |
| **Sent** | The mail server accepted the message. Allow time for inbox delivery. |
| **Failed or uncertain** | Check whether the provider already accepted the message before choosing **Retry delivery**. A retry could create a duplicate. |
| A failed Sent-folder copy | Use **Retry Sent-folder sync** to retry the copy without resending the message. |
| **Paused by host** | Check the [host email pause](maintenance.md#pause-email). The host setting overrides the portal setting. |

## 3. Add and maintain accounts

### Create an account

1. In Django administration, open **Accounts → Users → Add user**. Fill in **Username**, **First name**, **Group** and **Email**. Confirm the address with the intended user.
2. Expand **Account role**, choose the role below and save.
3. The generated password appears once. When email is enabled, the portal queues the login details and skips the Sent-folder copy. If email is unavailable, share the temporary password securely.
4. Ask the user to [sign in for the first time](customer.md#sign-in-for-the-first-time). They enter the temporary password again and choose a new password of at least eight characters.

| Role | Assign it to |
| --- | --- |
| **Customer** | A requester who submits and follows their own cases. |
| **Staff** | A support team member who handles routine cases and customer replies. |
| **Admin** | A trusted administrator who needs access to accounts, policies and system operations. |

### Move or deactivate an account

- **Change group.** Only administrators can move a customer. Open **Settings → People & access → Customer groups**, select the customer and **Assigned group**, then choose **Save assigned group**. The available companies and group summaries change. Previous cases keep their group, company and requester. Customers retain access to their own history.
- **Remove access.** When someone leaves, clear **Active** on their account and save. Check **Unassigned** for work that needs a new owner.

## 4. Set operating policies

Before inviting customers, review **Settings → Cases** and **People & access → Session timeout**.

| Setting | What to check |
| --- | --- |
| **Categories** and **Functional modules** | Keep at least one active category and module available. Check that customers can select them on a new case. |
| **People & access → Session timeout** | Check how long an inactive session should remain signed in. |
| **Upload and storage policies** | Review allowed file types, per-file size, file count and total size per submission, and storage per case. A case quota of 0 means unlimited storage per case. Existing files are retained. |

### Set the solution confirmation period

1. Open **Case lifecycle**. Enter **Calendar days** or **Hours**. The fields stay in sync. For a seven-day confirmation period, enter 7 days or 168 hours.
2. Set reminders in whole days before closure. For a seven-day period, use 3 for **Stage 2 reminder** and 1 for **Stage 3 reminder**. Both must fall between proposal and closure, with Stage 3 later than Stage 2. Enter 0 to disable a reminder. To disable automatic closure, set both reminders to 0 and clear both duration fields.
3. Review **Cases affected** and **Expected closure** before choosing **Save policy**. The preview shows a new proposal. Existing cases use their original proposal time, so shortening the period can close overdue cases **as soon as you save**.
4. Test with a sample proposal. Check that a customer reply cancels the deadline and returns the case to **Awaiting support**. See [case lifecycle](case-lifecycle.md) for the full sequence.

## 5. Verify and maintain the installation

### Check the customer experience

- [ ] Use non-sensitive test data to submit a customer case with an attachment. Check the customer can open it and a second customer in the same group sees only the authorised summary.
- [ ] Send a staff reply and propose a solution. Confirm it from the customer account and check the final status.
- [ ] If email is enabled, verify a notification in both the delivery list and the test inbox.
- [ ] Review **Settings → Audit & reports → Activity log** and limit **Data exports** to authorised people.

### Protect records and plan recovery

- **Retention.** Prefer **Case records → Archive case** to retain history. **Permanently delete** requires the exact reference. Choosing **Permanently delete case** irreversibly removes the case, conversation, events and files.
- **Backups.** Open **Settings → System → Database and backups**. Check the database name, size, case and user counts, and date of the newest verified backup. **Back up now** saves an encrypted copy on the host. Use **Download** to keep a copy off the host and secure the matching recovery key separately. Follow the [backup checks](maintenance.md#backups).
- **Recovery.** Read [Restore through the portal](maintenance.md#restore-through-the-portal) before restoring. A restore replaces active records, signs everyone out and switches off email. Test recovery periodically on an isolated installation.
- **Updates.** Follow the [maintenance checklist](maintenance.md#updates) and [migration checks](developer.md#upgrade-an-existing-database) before updating.

Never include account passwords, private keys or mail configuration in a case.
