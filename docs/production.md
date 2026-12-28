# Production infrastructure and handover

[Project home](../README.md) · [Windows Server and IIS](windows-production.md) · [Linux and Caddy](linux-production.md)

This repository provides a reproducible portal configuration. It contains no snapshot of a customer's host. Use the following inventory to rebuild the portal on an isolated host and to record differences privately. A Git checkout alone cannot restore a running installation.

## What belongs where

For a host with release inventories, see the [shared administration layout](deployment-layout.md). It gives operators the same paths on both platforms while the existing startup and approval controls retain their original paths.

| Layer | Reusable setup | Keep in the operator's private records |
| --- | --- | --- |
| DNS and HTTPS | One dedicated DNS name with a trusted certificate | DNS provider, records, validation method, renewal account, expiry alerts, emergency access |
| Web entry point | [IIS site rules](../deploy/windows/web.config.example) or [Caddy site](../deploy/linux/Caddyfile.example) | Active bindings and ports, certificate store, firewall policy, proxy settings, request limits |
| Application | [Shared production commands](../deploy/production.py), Django production settings and loopback-only Waitress | Deployed commit, runtime versions, installation paths, real domain, Django secret, service identity and permissions |
| Unattended startup | [Windows boot task](../deploy/windows/install-service.ps1) or [systemd unit](../deploy/linux/ticket-portal.service.example) | Service credentials, actual task or unit name, monitoring recipients and escalation procedure |
| PostgreSQL | Dedicated database owner, private listener, matching client tools, startup retry | Actual service, version, database and port, grants, credentials and network restrictions |
| Customer data and email | External uploads, saved email settings and one combined mail and deadline worker | Matched database and attachment backups, SMTP/IMAP credentials, queue status, sender authorisation and approved recipients |
| Recovery | [Weekly backup](../scripts/weekly_backup.py), [isolated restore](../scripts/recovery.py), release rollback | Off-host backup locations, separate recovery identity, configuration backup, verified restore date and accepted data-loss window |

Store secrets in an access-controlled secret store. Record references to them in your private handover record. Keep live configuration, logs, certificate files, database exports, recovered mail settings and remote access profiles outside source directories and Docker build contexts. Ignore rules help prevent accidental inclusion. They cannot remove earlier commits or protect files added forcibly.

## Shared Windows host

For an [existing YARP installation](windows-production.md#existing-yarp-installations), retain its protected backend and proxy. The following checklist applies to IIS installations.

On IIS the portal owns a dedicated site, a single hostname-specific [HTTPS SNI binding](https://learn.microsoft.com/en-us/iis/configuration/system.applicationhost/sites/site/bindings/binding), its own application pool and a separate static directory. Never host it under RD Web, a RemoteApp site or a shared default site.

1. Confirm independent console access with the host owner. Record the existing IIS sites, RD Web and gateway bindings, certificate assignments and a working RemoteApp and RDP sign-in in the private change record. Keep a protected IIS configuration backup outside Git.
2. Confirm that the proposed hostname, physical directory, application pool and loopback port are available. The IIS application pool needs read access to its site and static assets only. Do not grant it access to portal secrets or private files.
3. Check [ARR proxying](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/reverse-proxy-with-url-rewrite-v2-and-application-request-routing) and [allowed rewrite variables](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/setting-http-request-headers-and-iis-server-variables). If a shared setting must change, arrange a separate review with the host owner. Avoid server-wide rewrites, wildcard certificate changes, IIS resets and changes to RDP, gateway or firewall settings.
4. Verify that local application users cannot reach the trusted backend directly. Loopback alone cannot authenticate a proxy on a multi-user host. Use a separate host or an appropriate isolation boundary if this cannot be guaranteed.
5. Check the portal site with the [local read-only diagnostic](windows-production.md#5-install-automatic-startup). Verify HTTPS and the worker separately. The host owner should recheck RemoteApp, RD Web and RDP from an independent session. If a shared check fails, stop the change and revert only the new portal resources under the approved change plan.

## Rebuild and release checks

- Stage a reviewed commit on an isolated host. Use one of the two production guides. Keep outbound mail paused and block access to production inboxes. Never start a rehearsal against the live database.
- Restore the matching database, uploads and saved mail configuration to unused locations. Verify a customer and staff sign-in, group isolation, a private attachment, the case history and the expected public link in a controlled email.
- Test worker recovery, a delayed database start, reboot without sign-in, a weekly encrypted backup and a restore. Confirm the certificate manager renews and serves the correct certificate. Arrange independent monitoring of HTTPS, the worker, backup age and certificate expiry.
- Take a fresh matched backup before cutover and stop all previous writers. Never run two active mail workers against the same installation. Preserve the prior release. Use code rollback only with a compatible database. Otherwise rehearse an isolated restore and reconcile newer writes first.
- Keep deployment a separate operator action. This repository does not install an automatic GitHub deployment workflow. Check any organisation-managed integrations before merging into a branch tracked by a server.
