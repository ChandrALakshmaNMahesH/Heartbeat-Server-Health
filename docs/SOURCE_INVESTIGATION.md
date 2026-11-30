> **Note (v2.1.0):** the investigation screens were removed from the UI; investigation runs internally as part of discovery. The read-only command-line report described below (`python -m app.cli.investigate`) still works and is the way to look at raw sources.

# Source Investigation (Phase 1)

Goal: find out **where the existing logs come from** — index, application, host, IP, agent, broker identity, environment, first/last seen, heartbeats — **before** any broker is assigned.

## Step 1 — Command-line report (before the UI exists)

```bash
cd /opt/modern-algos-heartbeat-platform/current/backend
sudo -u ma-heartbeat env ENV_FILE=/opt/modern-algos-heartbeat-platform/.env \
  ../venv/bin/python -m app.cli.investigate --hours 24 --out /tmp/es_investigation
#   --pattern 'kedia-*'          narrow to one pattern
#   --hours 168                  look back a week (max 720)
#   --candidates A,B,C           application names to report on (default: every observed application)
#   --heartbeat-message '...'    if heartbeats use a different phrase
```

Output: `/tmp/es_investigation.md` (readable) and `.json` (complete). It answers, per index and per source:

1. Which index contains the logs? → *Indices* and *All observed sources* tables.
2. Which application generated them? → `application` role value.
3. Which hostname? → `host.name` / `host.hostname` / … value.
4. Which server IP? → aggregated `host.ip` values.
5. Which agent/service? → `agent.name`, `agent.type`, `service.name`, `log.file.path`.
6. Which broker? → value of the broker identity field, **if the documents contain one**.
7. Which environment? → environment field value.
8. / 9. First and latest document → within the scan window (`--hours`).
10. Heartbeats present? → heartbeat document count per source.
11. Multiple sources for the same application? → *Application candidates* → "multiple sources".
12. Conflicting identities? → "CONFLICTING broker values".

Anything absent is printed as **UNAVAILABLE**. Nothing is inferred from names.

## Step 2 — In the UI

* **Index Inventory** — every index with size, document count, newest/oldest document, detected fields; open an index to see its full mapping and browse raw documents (time-bounded, filter by application/host/text/heartbeat only).
* **Source Investigation** — run scans (pattern + look-back), see scan history and warnings, and trace any application names you type in (nothing is built in) side by side.
* **Log Source Explorer** — all observed sources with search, filters (status, mapping, index pattern, broker, application, host/IP, heartbeats yes/no, seen-between), sorting and pagination. Open a source for: *why this status*, every identified field, the latest document (redacted), field resolution, and other sources of the same application.

## Identification statuses

| Status | When |
|---|---|
| **CONFIRMED** | The source → broker mapping was confirmed — by an administrator, or by automatic discovery (`auto-discovery`) when the logs carry an unambiguous broker field and Automatic mode is on. |
| **PROBABLE** | Exactly one broker source rule matches — by identity value (shared index) or by dedicated index pattern — and nothing contradicts it. |
| **UNRESOLVED** | No rule matches; or the broker identity value is not mapped to a configured broker; or the application name is missing. |
| **CONFLICTING** | More than one broker matches; or the same application + host + index pattern carries several broker identity values; or a confirmed mapping is contradicted by new identity evidence. |
| **IGNORED** | An administrator marked it as noise (reason recorded). |

Each source carries the list of reasons behind its status, shown in the UI and API.

## Example: `strategies_create`

Even if a broker named Kedia exists, a `strategies_create` source in an index with **no** Kedia rule and **no** Kedia identity value stays **UNRESOLVED** — the platform does not assign it because the name appeared in an older Kedia configuration. An administrator confirms its owner on **Source → Broker Mapping** after verifying it.
