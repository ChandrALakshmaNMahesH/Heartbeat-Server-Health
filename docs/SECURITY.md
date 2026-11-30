# Security

## Authentication

* Passwords: **bcrypt** (cost 12); minimum 10 characters with letters and digits; max 72 bytes.
* Sessions: HS256 **JWT** signed with `JWT_SECRET` (≥ 32 chars, required at startup), expiry `JWT_EXPIRE_MINUTES` (480). The token carries the user's `token_version`; **logout, password change/reset, role change and deactivation increment it, revoking every existing session of that user.**
* Lockout: `LOGIN_MAX_FAILURES` (5) wrong passwords → locked for `LOGIN_LOCKOUT_MINUTES` (15). Unknown usernames take the same bcrypt time (no user enumeration). In addition the application limits sign-in attempts to 30 per 5 minutes per client address (HTTP 429); the address is the TCP peer, so a forged `X-Forwarded-For` header does not bypass it.
* Accounts created or reset by an administrator must change their password (banner + Settings → My account).
* The token is kept in the tab's `sessionStorage` (cleared when the tab closes), never in cookies, so no CSRF surface.

## Roles and permissions

| Permission | Super Admin | Broker Admin | Operator | Viewer |
|---|:-:|:-:|:-:|:-:|
| View monitoring, alerts, brokers, apps, hosts, discovery (scoped) | ✓ | ✓ | ✓ | ✓ |
| View observed sources (scoped) | ✓ | ✓ | ✓ | ✓ |
| Acknowledge alerts | ✓ | ✓ | ✓ | |
| Edit broker (not its code) | ✓ | ✓ | | |
| Create / delete brokers, change broker code | ✓ | | | |
| Create/edit/enable/disable/delete applications, hosts | ✓ | ✓ | | |
| Propose / confirm source mappings, ignore sources | ✓ | ✓ | | |
| Approve / reject discoveries | ✓ | ✓ *per broker flag* | | |
| Raw Elasticsearch access (indices, mappings, documents), run scans | ✓ | | | |
| Users, settings, schedules, audit log | ✓ | | | |

## Broker isolation (server-side)

Every query for broker-owned data is filtered by the caller's assigned broker IDs in the backend (`AccessScope`), and object lookups outside scope return **404** so other brokers' existence is not revealed. Hiding things in the UI is cosmetic only. Unresolved sources/discoveries (no broker yet) and raw Elasticsearch access are Super Admin only, because they may belong to any broker. Automated tests cover list filtering, direct ID access, writes, approvals and alert acknowledgement across brokers.

## Secrets

* All secrets live only in `/opt/modern-algos-heartbeat-platform/.env` (mode 640, `root:ma-heartbeat`). The Settings page shows configuration without secrets, and not even the Elasticsearch address.
* Elasticsearch error messages are scrubbed before they are stored or shown: URLs, IP:port pairs, host names and configured credentials are removed. Cluster name/version are shown to Super Admins only.
* The live-update stream carries monitoring data only (names, statuses, times, host names seen in the logs) — no Elasticsearch address, credentials or query details.
* The logger redacts `password`, `secret`, `token`, `api_key`, `authorization` keys and URL credentials; audit log details are redacted the same way.
* Sample log documents are stored and returned with sensitive keys (`password`, `token`, `secret`, `api_key`, `authorization`, `credential`, `cookie`) replaced by `***REDACTED***` and long values truncated.
* No credentials are hardcoded; there is no default admin password (created interactively by `app.cli.bootstrap`).

## Network exposure

* The platform listens on **one** port (default 8090) and binds to **127.0.0.1** by default; `app.serve` refuses any other bind address unless `API_ALLOW_NON_LOCAL_BIND=true` is set deliberately. Whether 8090 is reachable from outside the server is decided by the AWS security group, which this platform never changes.
* The database is a local file (`data/heartbeat.db`, mode 640, owned by `ma-heartbeat`); there is no database network port.
* Elasticsearch access is read-only by design (no write calls exist); use a read-only ES user (see `ELASTICSEARCH_INTEGRATION.md`).
* Recommended access path: SSM port forwarding or VPN. Opening the port in the security group requires approval and should be restricted to known CIDRs.
* Response headers set by the application itself: `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, strict `Content-Security-Policy` (scripts from self only; zero CSP violations in the browser tests), `Cache-Control: no-store` on the API.
* There is no TLS on port 8090 itself. Use the SSH tunnel / SSM port forwarding, or a VPN. For HTTPS, put the optional nginx site (with a certificate) in front — an authorised nginx change.

## Input validation

Pydantic schemas validate every body and query (lengths, ranges, IANA timezones, IP addresses, safe field-name and index-pattern characters). Index names in URLs are validated against a strict pattern before reaching Elasticsearch. Free-text search on raw documents uses `simple_query_string` (no scripting). All SQL goes through SQLAlchemy parameter binding.

## Service hardening

systemd units run as the unprivileged `ma-heartbeat` user with `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, kernel protections, memory and CPU caps. Application code is owned by root and read-only for the service account.

## Audit

`audit_logs` records sign-ins (success, failure, lockout), sign-out, password changes, user changes, broker/application/host/schedule/setting changes, scans, mapping proposals/confirmations/rejections, discovery approvals/rejections and alert acknowledgements, with user, time, entity, details and client IP.

## Known limitations

* No SSO/MFA (local accounts only).
* No email or other notifications in this phase (by requirement); incidents are visible in the UI only.
* Revocation is per user (all sessions) rather than per session.
* If Elasticsearch security is disabled on the cluster, read-only access cannot be enforced by Elasticsearch itself.
