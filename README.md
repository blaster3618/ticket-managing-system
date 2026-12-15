# Ticket Support System

A Django 5.2 and PostgreSQL portal for customer support. Customers submit cases and review proposed solutions. Support teams manage queues, hand over cases and keep internal notes separate from public replies.

## Start the portal

For a new installation, use Docker with Linux containers and Compose. Start Docker, then run the launcher from the project folder. The first run needs internet access.

| Installation | Start | Stop |
| --- | --- | --- |
| Docker on Windows | Double-click `start-portable.bat` | `docker compose down` |
| Docker on macOS or Linux | `sh ./start-portable.sh` | `docker compose down` |
| Existing Windows installation with a configured native runtime | Double-click `start-local.bat` | Press Ctrl+C in the launcher |

After the Docker launcher finishes, create the first administrator **only for an empty database**.

```sh
docker compose exec app python manage.py createsuperuser
```

Open the [portal](http://127.0.0.1:8080/) or [Administration](http://127.0.0.1:8080/admin/) on the host. The launchers support LAN access. For local-only access on a configured native Windows installation, run `powershell -File .\start-local.ps1` without `-Lan`.

**Moving an existing installation?** Native Windows and Docker use separate storage. Copying the repository does not transfer cases or attachments. Two copies using the default Compose project on the same Docker engine share volumes. Follow the [maintenance guide](docs/maintenance.html) before moving or upgrading. Avoid `docker compose down --volumes` because it deletes stored data.

## Set up the team

1. In Administration, create customer groups and companies, then add users and assign roles. New users must change their temporary password at first sign-in.
2. In **Settings → Email**, configure the mailbox for onboarding, password recovery and case correspondence. If email is unavailable, securely share the temporary password shown when creating an account.
3. Review upload limits, permitted file types and the deadline for confirming a proposed solution. Administrators can review changes under **Settings → Audit & reports → Activity log**.

## Work a case

- **Customers** describe the scenario, expected result and actual result. They can open their own cases. Seeing another customer's row in a company queue does not grant access to its conversation or files.
- **Support staff** claim cases, set classifications, add internal notes and hand work to another owner. A public reply must request a customer response or propose a solution.
- **Customers** can confirm a solution to close the case or reply to return it to **Awaiting support**. A configured deadline can close unanswered proposals. Closed cases are final.
- **Attachments** go with a new case, reply or internal note. A failed upload can be retried without resending the message.

See the [case lifecycle](docs/case-lifecycle.md) for transitions and deadlines and the [data dictionary](docs/data-dictionary.md) for reporting fields and audit records.

## Maintenance and development

Open [START-HERE.html](START-HERE.html) locally for setup and handover instructions. The [maintenance guide](docs/maintenance.html) covers backups, recovery keys, updates, restores, email and troubleshooting. Keep runtime settings, credentials, backups and private attachments out of Git.

For isolated checks, use Python 3.12 in an activated virtual environment. The test settings use in-memory SQLite and disable portal mail.

```sh
python -m pip install -r requirements.txt
python manage.py check --settings=config.test_settings
python manage.py test accounts tickets mail_integration --settings=config.test_settings
```

Use a separate PostgreSQL test database to verify PostgreSQL-specific behavior before deployment.
