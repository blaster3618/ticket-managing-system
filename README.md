# Support ticket portal

Production application: Django 5.2 LTS, Python 3.12, PostgreSQL 14+ and server-rendered HTML. The separate `prototype/` remains a throwaway UI reference.

## Local setup

1. Create a Python 3.12 virtual environment: `python -m venv .venv`, activate it, then `python -m pip install -r requirements.txt`.
2. Create a PostgreSQL database and dedicated user. Set the environment variables listed in `.env.example` in your shell; the app does not automatically load `.env` files. Use a random `DJANGO_SECRET_KEY`. Set `DJANGO_DEBUG=1` only locally.
3. Run `python manage.py migrate`, then `python manage.py createsuperuser`.
4. Run `python manage.py runserver 127.0.0.1:8000` and sign in. New accounts must change their initial password before continuing.
5. In Administration, create companies and user accounts with first/last names and company. Add support members to the `Support` group. `is_staff` alone does not grant support or account administration. Only superusers manage accounts, groups and companies.

## Accounts and recovery

Provision initial passwords through your existing secure channel. For recovery, verify identity outside the portal, set a new password in Administration, and enable **Must change password**. Disable accounts instead of deleting them to retain history. Company membership does not grant access to another person's tickets.

## Verification

`python manage.py test accounts tickets` (omit `tickets` until stage 2). The PostgreSQL test user needs permission to create a test database; production users should not have that permission. Run `python manage.py check` and `python manage.py makemigrations --check --dry-run`.

## Deployment boundary

The first three stages are development functionality, not a production launch. Stage 6 covers HTTPS, host-level login throttling, recovery verification and pilot acceptance. Waitress is pinned for a Windows-compatible production WSGI server; serving static files and TLS belongs to the selected host. Never expose the development server publicly.

## Design and plan

- [Seven-stage implementation plan](docs/superpowers/plans/2026-09-27-support-portal.md)
- [Agreed workflow and requirements](docs/superpowers/specs/2026-09-27-support-portal-design.md)
- [Coinbase design reference](DESIGN.md)

## Prototype reference

Run `node prototype/serve.cjs` and open `http://127.0.0.1:8765/prototype/?variant=A&role=support`. Run `node prototype/check.cjs` for its workflow checks. Prototype data is temporary and is not connected to the Django application.
