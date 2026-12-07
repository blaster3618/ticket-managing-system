# Case lifecycle

Cases use the labels shown in the portal: **Awaiting support**, **Awaiting customer**, **Awaiting third party**, **Solution proposed**, **Closed**, and **Closed without response**. New cases start in **Awaiting support**. Claiming, reassignment, classification, priority changes, and internal notes do not change the status.

The sidebar's collapsible **Waiting** group contains **Awaiting support**, **Awaiting customer**, and legacy **Awaiting third party** cases. Existing third-party cases remain readable and can move to supported statuses; new transitions into that status are unavailable. Staff can request a customer response or return a case to Awaiting support when work resumes. Customer replies also return it to Awaiting support.

| Event | Result |
| --- | --- |
| Support requests a customer response | Awaiting customer |
| Support returns the case to its queue | Awaiting support |
| Customer replies, with or without attachments | Awaiting support |
| Support chooses **Propose a solution** on a public reply | Solution proposed |
| Customer confirms the solution | Closed |
| Customer selects **Issue not resolved** or replies to a proposed solution | Awaiting support |
| The configured solution deadline passes without a response | Closed without response |

For every active case, a support public reply must choose one action: **Request customer response** or **Propose a solution**. The action field starts blank, and submitting without a choice is rejected. Internal notes are staff-only and do not change status. A proposed solution starts the configured confirmation deadline; customer confirmation closes the case, while **Issue not resolved** returns it to Awaiting support. Closed and Closed without response are final: further replies or uploads require a new ticket. The existing duplicate-case closure and archive/restore workflows remain available; restoring an archive does not reopen a finished case.

Attach files when creating a case, reply, or internal note. There is no standalone upload action. Failed files can be retried against the saved submission without creating another message, status change, or notification.

## Admin configuration

### Groups and companies

A **group** may have multiple **companies**. Manage them together in **Django administration → Accounts → Groups → select a group**. Add company names in the **Companies** section and keep **Active** selected for companies that may receive new cases. The group itself is automatically available as a company choice; do not add a duplicate company with the group's name. Business groups are separate from the role groups used for account permissions.

A customer can open cases only for the group assigned to their profile, choosing the group itself or one of its active companies. Administrators assign the profile group when managing the user. Customers cannot change their group assignment in their profile. Support staff creating a case on a customer's behalf can choose any group and one of its active companies, including that group itself.

When a customer creates a case, **Group** is filled from their profile and cannot be changed. They choose **Company requiring support** from the group itself or its active companies. Support staff can choose another group on behalf of the customer; switching the group resets the company choices and affects only this new case. Reviewed incoming emails follow the same staff selection rules for new cases; replies to existing cases retain their saved group and company.

A group remains available for cases even when it has no active companies. Deactivate retired companies instead of deleting those already referenced by cases.

A customer's assigned group permits summaries of that group's cases in the organisation table, but does not grant access to another customer's conversation. Customers retain full access to their own historical cases after their profile group changes. To/Cc email addresses do not grant group or conversation permissions.

Each case stores its selected group, company and submitted names. Existing cases are not reassigned when a profile group changes. Renaming or deactivating a company preserves its name on historical cases, emails and exports. Cases for the group itself display its saved group name as the company. The database and CSV schema keep their existing technical identifiers; see the data dictionary for the display-name mapping. Back up and apply migrations before restarting the portal.
