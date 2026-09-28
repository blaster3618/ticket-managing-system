# Support portal UI prototype

Throwaway design study: which layout makes support work and customer follow-up easiest? Three structurally different layouts for both roles use the Coinbase reference in `../DESIGN.md`. No hero section.

Run from the project folder:

```sh
node prototype/serve.cjs
```

Open http://127.0.0.1:8765/prototype/?variant=A and use the floating bottom switcher or left/right arrow keys. Arrow keys keep their normal behavior in input controls and dialogs.

Use **Preview as** in the header to switch between support staff (Alya Rahman) and customer (Amir Hassan). Direct customer link: http://127.0.0.1:8765/prototype/?variant=A&role=customer. The role and layout stay in the URL; edits stay in memory only.

Customer layouts: A is a personal ticket table, B is a split conversation inbox, C groups request cards by next action. Customers see their own sample tickets and public conversation only; try creating a request, replying to a question, confirming a resolved ticket, and reopening it. Internal notes and staff handover history are excluded from customer rendering. This demonstrates the intended visibility, not a security boundary: all fictional data lives in the browser.

- `?variant=A`: sidebar and scannable ticket table; open a case in a dialog.
- `?variant=B`: horizontal navigation and split inbox; work on a conversation beside the list.
- `?variant=C`: status columns and case cards; open a card for details.

Try searching, category/priority filters, queue views, New ticket, Claim case, Public reply, Internal note, Reassign, Set waiting, Resolve, Close, and Reopen. The sample session is Alya Rahman. Claim an unassigned case to try ownership; choose an owned case to hand it to another teammate.

All data is fictional and stored in memory. Reload resets edits. There is no login, real account lookup, email, database, authorization enforcement, or production service. The staff-created form accepts a sample requester name solely for the visual study. Production must use the account selection and server-side access controls in the design spec. The server refuses `NODE_ENV=production` and serves only the three preview assets on loopback.

Run the small interaction check:

```sh
node prototype/check.cjs
```

No layout is approved yet. Keep this study outside the production application; capture the selected layout and rationale after user review, and implement it against the real permission model. No implementation issue is linked to this repository yet.
