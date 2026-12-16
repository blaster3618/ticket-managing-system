# Case lifecycle

[Project home](../README.md) · [Customer guide](customer.md) · [Support guide](support.md)

New cases start in **Awaiting support**. Claiming, reassignment, classification, priority changes and internal notes leave the status unchanged.

Open **Waiting** to see **Awaiting support** and **Awaiting customer**. Older **Awaiting third party** cases remain readable and can move to a supported status. This legacy status is unavailable for new transitions.

| Event | Result |
| --- | --- |
| Support requests a customer response | Awaiting customer |
| Support returns the case to its queue | Awaiting support |
| Customer replies, with or without attachments | Awaiting support |
| Support chooses **Propose a solution** on a public reply | Solution proposed |
| Customer confirms the solution | Closed |
| Customer selects **Issue not resolved** or replies to a proposed solution | Awaiting support |
| The configured solution deadline passes without a response | Closed without response |

When sending a public reply, support must select **Request customer response** or **Propose a solution**. A proposed solution starts the configured confirmation period. A customer reply cancels that deadline. **Closed** and **Closed without response** are final. Further work requires a new case. Restoring an archived case preserves its status.

Attach files when creating a case, reply, or internal note. There is no standalone upload action. Failed files can be retried against the saved submission without creating another message, status change, or notification.

## Groups and companies

Each group has one active parent company. The [administrator](administrator.md) can rename it independently and add or retire subsidiaries. The parent cannot be deactivated, moved or deleted separately. Company names are unique within each group, ignoring capitalisation and leading or trailing spaces.

Every case references a group and a company belonging to it. The customer's assigned **Group** is fixed on the form. **Company requiring support** defaults to the parent and lists each active company once. Support staff can select any active group for a new case on a customer's behalf, including when reviewing incoming mail. Changing the group refreshes the company choices. Replies retain the case's original links.

[Archiving a group](administrator.md#archive-restore-or-delete-a-group) stops new submissions for it. Existing cases keep their current status, access rules and reply options. A group with any case history cannot be deleted.

Changing an account's assigned group affects available summaries and new submissions. Customers keep access to their own historical cases. Neither a summary nor a To or Cc address grants access to another customer's conversation or files.

The case keeps its submitted labels when a company is renamed or retired. Older cases without a company link now reference their group's parent and retain their original labels. See the [data dictionary](data-dictionary.md) for reporting fields and the [developer guide](developer.md#upgrade-an-existing-database) for migration checks.
