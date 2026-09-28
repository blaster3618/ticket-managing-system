# Ticket Managing System

Support portal for customers and internal employees, with one shared support team. Current source contains the design, implementation plan, and a throwaway UI prototype; the production application is planned.

## Project documents

- [Workflow and design](docs/superpowers/specs/2026-09-27-support-portal-design.md)
- [Implementation plan](docs/superpowers/plans/2026-09-27-support-portal.md)
- [Coinbase-inspired UI reference](DESIGN.md)

Variant A is selected for both support and requester portals, with no hero section. The plan includes structured descriptions, component configuration, requester priority with private staff overrides, attachments, and reporting exports. Google and Outlook mail integration is a later phase.

## Preview

Requires Node.js. From the repository folder:

```sh
node prototype/serve.cjs
```

Open <http://127.0.0.1:8765/prototype/?variant=A&role=support> or <http://127.0.0.1:8765/prototype/?variant=A&role=customer>. The prototype uses fictional data in browser memory; reloading resets changes. It has no production authentication or database. The expanded form requirements are documented in the plan and have not yet been added to the prototype.

Run the interaction check:

```sh
node prototype/check.cjs
```

See [prototype instructions](prototype/README.md) for the other layouts and sample interactions.
