# Production infrastructure and handover

[Project home](../README.md) · [All guides](README.md) · [Windows Server and IIS](windows-production.md) · [Linux and Caddy](linux-production.md)

Use this checklist to choose a production host, record what an operator needs to recover it and approve a change of service. You can install and use the portal locally before choosing how to provide public access.

## Choose a deployment path

| Your situation | Start here | For an existing installation |
| --- | --- | --- |
| Windows Server with IIS | [Prepare the host and IIS site](windows-production.md#before-you-start) | [Operate](windows-production.md#daily-operation) or [update and roll back](windows-production.md#update-and-rollback) |
| Dedicated Linux host with systemd and Caddy | [Prepare a new host](linux-production.md#prepare-a-new-host) | [Operate and recover](linux-production.md#operation-and-recovery) or [switch releases](linux-production.md#update-a-compatible-release) |
| Windows with an existing YARP proxy | [Keep the protected launcher and check the adapter](windows-production.md#existing-yarp-installations) | Follow the host’s approved switch procedure |
| Managed host with two verified releases and file inventories | [Optional shared administration layout](deployment-layout.md) | [Check or refresh directory links](deployment-layout.md#use-and-refresh) |

**Moving a portal?** Start with the [rebuild and release checks](#rebuild-and-release-checks). Keep the original installation available for recovery. Follow the existing database path in the platform guide.

## What belongs where

A Git checkout supplies reusable configuration and scripts. Recovery also requires private host records, the matching data and a working recovery key. Record the following in the operator’s private handover.

| Layer | Reusable setup | Keep in the operator's private records |
| --- | --- | --- |
| DNS and HTTPS | One dedicated DNS name with a trusted certificate | DNS provider, records, validation method, renewal account, expiry alerts, emergency access |
| Web entry point | [IIS site rules](../deploy/windows/web.config.example) or [Caddy site](../deploy/linux/Caddyfile.example) | Active bindings and ports, certificate store, firewall policy, proxy settings, request limits |
| Application | [Shared production commands](../deploy/production.py), Django production settings and loopback-only Waitress | Deployed commit, runtime versions, installation paths, real domain, Django secret, service identity and permissions |
| Unattended startup | [Windows boot task](../deploy/windows/install-service.ps1) or [systemd unit](../deploy/linux/ticket-portal.service.example) | Service credentials, actual task or unit name, monitoring recipients and escalation procedure |
| PostgreSQL | Dedicated database owner, private listener, matching client tools, startup retry | Actual service, version, database and port, grants, credentials and network restrictions |
| Customer data and email | External uploads, saved email settings and one combined mail and deadline worker | Matched database and attachment backups, SMTP/IMAP credentials, queue status, sender authorisation and approved recipients |
| Recovery | [Weekly backup](../scripts/weekly_backup.py), [isolated restore](../scripts/recovery.py), release rollback | Off-host backup locations, separate recovery identity, configuration backup, verified restore date and accepted data-loss window |

Keep secrets in an access-controlled secret store. Record references to them in the handover. Keep live configuration, logs, certificate files, database exports, recovered mail settings and remote access profiles outside source directories and Docker build contexts. Ignore rules cannot remove earlier commits or protect files added forcibly.

For a host with release inventories, see the [shared administration layout](deployment-layout.md). It gives operators the same paths on both platforms while the existing startup and approval controls retain their original paths.

## Shared Windows host

For an [existing YARP installation](windows-production.md#existing-yarp-installations), retain its protected backend and proxy. The following checklist applies to IIS installations.

On IIS the portal owns a dedicated site, a single hostname-specific [HTTPS SNI binding](https://learn.microsoft.com/en-us/iis/configuration/system.applicationhost/sites/site/bindings/binding), its own application pool and a separate static directory. Never host it under RD Web, a RemoteApp site or a shared default site.

### Before changing IIS

1. Confirm independent console access with the host owner. Record the existing IIS sites, RD Web and gateway bindings, certificate assignments and a working RemoteApp and RDP sign-in. Keep a protected IIS configuration backup outside Git.
2. Confirm the hostname, physical directory, application pool and loopback port are available. Give the IIS application pool read access only to its site and static assets. Keep portal secrets and private files out of its reach.
3. Check [ARR proxying](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/reverse-proxy-with-url-rewrite-v2-and-application-request-routing) and [allowed rewrite variables](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/setting-http-request-headers-and-iis-server-variables). If a shared setting must change, arrange a separate review with the host owner. Avoid server-wide rewrites, wildcard certificate changes, IIS resets and changes to RDP, gateway or firewall settings.
4. Verify that local application users cannot reach the trusted backend directly. Loopback alone cannot authenticate a proxy on a multi-user host. Use a separate host or an appropriate isolation boundary if this cannot be guaranteed.

### Before handing back the server

Check the site with the [local read-only diagnostic](windows-production.md#5-install-automatic-startup). Verify HTTPS and the worker separately. Ask the host owner to recheck RemoteApp, RD Web and RDP from an independent session. If a shared check fails, stop the change and revert only the new portal resources under the approved change plan.

## Rebuild and release checks

### Check the HTTPS boundary

Use the production configuration for the intended hostname. The proxy must replace forwarded headers and keep the application listener private. Check that a signed-out visit to `/settings/` asks for sign-in, the login page loads its styles, and an unexpected hostname cannot reach the portal. Verify the HTTPS address again from a device outside the host network before inviting customers.

The [production settings](../config/production.py) set a one-hour HSTS policy for the portal host. Django's deployment check can report `security.W005` and `security.W021` because subdomain coverage and preload are off. Review those choices with the domain owner before changing them. See [Django's HSTS guidance](https://docs.djangoproject.com/en/5.2/ref/middleware/#http-strict-transport-security).

### Rehearse in isolation

- [ ] Stage a reviewed commit on an isolated host using the matching platform guide. Keep outbound mail paused and block access to production inboxes. Never connect a rehearsal to the live database.
- [ ] Restore the matching database, uploads and saved mail configuration to unused locations. Confirm a customer and a staff member can sign in. Check group isolation, a private attachment and case history.
- [ ] Verify the public link in a controlled email using an isolated test destination. Keep production delivery disabled.
- [ ] Test worker recovery, delayed database startup and a reboot without sign-in. Complete an encrypted weekly backup and a test restore.
- [ ] Confirm certificate renewal serves the correct certificate. Arrange independent monitoring of HTTPS, the worker, backup age and certificate expiry.

### Switch and hand over

- [ ] Confirm who approves the switch and who can restore service. Keep deployment a separate operator action. This repository has no automatic GitHub deployment workflow. Check organisation-managed integrations before merging a branch tracked by a server.
- [ ] Stop all previous writers, take a fresh matched backup and verify it before switching traffic. Preserve the prior release. Never run two active mail workers against the same installation.
- [ ] Run the platform health check. Repeat the sign-in and private attachment checks through the intended HTTPS address. Confirm the sender, portal address and recipients before resuming approved delivery.
- [ ] Record the active version, backup location, restore test result and monitoring contacts in the private handover.

**If a check fails**, keep writers stopped while you identify the active release and schema. Use [Windows rollback](windows-production.md#update-and-rollback) or [Linux rollback](linux-production.md#rollback-and-failed-switches) only with a compatible database. Otherwise restore in isolation and reconcile newer writes before returning to service.
