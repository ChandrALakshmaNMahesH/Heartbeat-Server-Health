# Architecture

This is a **modular monolith** sized for a shared 2 vCPU / 4 GB host. It runs as two processes with one SQLite file. There is no nginx change, no database server, and no Redis, Kafka, Kubernetes or microservices. None of these is needed at this scale: tens of brokers and hundreds of applications polled every 10 s.

```
 Browser (React SPA)  ──── HTTP :8090 ────►  ma-heartbeat-api   (FastAPI/uvicorn, 1 process, MemoryMax 384M)
   ▲   one fetch-stream (SSE)                 ├ /                 built UI (index.html, /assets, /brand)
   └──────────────────────────────────────────├ /api/v1/…         REST (auth, RBAC + broker scope, admin)
                                              ├ /api/v1/stream    Server-Sent Events: live snapshot on change
                                              └ watchdog thread   incident if the worker stops heart-beating
                                                      │ reads (WAL: never blocked by writers)
                                                      ▼
                                     /opt/…/data/heartbeat.db   (SQLite, WAL, busy_timeout, FK on)
                                                      ▲ short write transactions
                                                      │
                                         ma-heartbeat-worker (1 process, MemoryMax 384M, file-lock singleton)
                                              ├ heartbeat engine   tick 1 s, per-app poll (default 10 s)
                                              ├ discovery engine   every 5 min over the last 60 min ─┐
                                              └ maintenance        retention                         │ read-only
                                                                                                     ▼
                                                                         Elasticsearch 7.14 (existing)
```

The existing Grafana, Grafana Emailer, Prometheus, nginx and the existing heartbeat components are not part of this system and are not touched.

## Why SQLite

- **Writers.** There is one writer of heartbeat data (the worker), plus occasional admin writes from the API.
- **Write volume.** At 10 s polling for 200 applications, writes run at roughly 20 small rows per second, well below SQLite's capacity on local disk.
- **Readers.** WAL mode lets the API and the live stream read while the worker writes. `busy_timeout` (15 s) makes a second writer wait instead of failing. This is tested with 4 concurrent writers × 40 commits.
- **Long transactions are avoided.** Discovery runs all Elasticsearch queries **before** opening a write transaction, so the write lock is never held while waiting on the network.
- **Backup.** A backup is one file, made with the online backup API (see [BACKUP_RESTORE.md](BACKUP_RESTORE.md)).
- **When to move to a server database.** Consider one if the platform has to run on several hosts, or write volume grows by orders of magnitude. The SQLAlchemy models and `insert_ignore` helper are dialect-aware, so that move is a migration, not a rewrite.

## Live updates (Server-Sent Events)

- **Connection.** The browser opens **one** request, `GET /api/v1/stream`, using `fetch` with the `Authorization` header, so the token is never in a URL or an access log.
- **Change detection.** Every `SSE_CHECK_SECONDS` (1 s) the server builds a snapshot from SQLite only (never from Elasticsearch). It sends a `snapshot` event **only when something changed**. Otherwise it sends a `ping` every 15 s so proxies keep the connection open.
- **Shared work.** Snapshots are cached per broker-visibility scope, so 20 open browsers cost one query per second, not twenty.
- **Contents and access.** A snapshot holds brokers with counts and last activity, applications with status and timings, the Elasticsearch and engine state, and the platform defaults. It is filtered by the user's broker access on the server.
- **Revocation.** The account is re-checked every 30 s. A deactivated user, or a user whose sessions were revoked, receives an `auth` event and is signed out.
- **Client side:**
  - It reconnects with exponential back-off and jitter (1 s → 30 s).
  - A watchdog reconnects if nothing arrives for 45 s.
  - While reconnecting, the last data stays on screen with a banner.
  - Unchanged items keep their object identity, so memoised cards do not re-render.
  - Only the small "x s ago" labels tick each second, from one shared timer.
- **No polling.** In the browser test, 0 API requests were made in 30 s of watching the dashboard.

## Modules (backend/app)

| Package | Responsibility |
|---|---|
| `core/` | Settings from `.env`, JSON logging with redaction, error envelope, bcrypt/JWT, permissions, cross-process file locks |
| `database/` | SQLite engine (WAL, busy_timeout, foreign keys), UTC-aware datetime type, `insert_ignore` |
| `models/` | 19 tables (see [DATABASE.md](DATABASE.md)) |
| `integrations/elasticsearch/` | **Read-only** gateway (no write methods exist), field-role resolution, error scrubbing (no addresses or credentials in messages) |
| `source_investigation/` | Time-bounded composite aggregations per index group, identification rules, persistence |
| `discovery/` | Observed sources → discovery records; automatic mode (broker from the broker field); approve/reject |
| `monitoring/` | Heartbeat engine, status rules, schedules, availability |
| `services/` | Incidents with deduplication, audit log, settings, **live snapshot** |
| `api/v1/` | REST routers plus `stream.py` (SSE) |
| `workers/runner.py` | Worker process (threads plus file-lock singleton) |
| `cli/` | `bootstrap` (first admin), `backup` (create/verify), `investigate` (report without a database) |
| `main.py`, `serve.py` | App factory; serves the built UI when `FRONTEND_DIST` is set; graceful shutdown |

## Statuses

| Status | Meaning | Colour |
|---|---|---|
| **UP** | Last `HeartBeat : OK` event time is within the timeout (30 s) | green |
| **DOWN** | A heartbeat was seen before, and none within the timeout | red |
| **UNKNOWN** | Never seen since monitoring started | neutral grey |

How the engine keeps these statuses correct:

- **Elasticsearch outage.** It **freezes** statuses: no application is marked DOWN because Elasticsearch is unreachable. One platform incident is recorded, and the cards show "Paused — Elasticsearch unavailable".
- **Broker isolation.** Each query is filtered by the application name **and** the broker's identity field/value, so one broker's heartbeat never updates another broker's application.
- **Delayed and out-of-order events.** Freshness uses the **event timestamp**. `last_heartbeat_at` only moves forward. Events are deduplicated on (application, event time). Future-dated events beyond 60 s are ignored.

## Discovery

- **Schedule.** Discovery runs every 5 min over the last 60 min of logs.
- **Automatic mode** (default). Brokers are created automatically:
  - from a broker field in the logs, such as `fields.Broker = ZERODHA`, or
  - when the logs have no broker field (the layout on the real cluster), from the **index name prefix**: `kedia-*` → KEDIA, `univest-*` → UNIVEST. Infrastructure indices (metricbeat-\* …) never become brokers.

  Applications that log the heartbeat message and have exactly one clear broker are approved by `auto-discovery`; log-only sources are set aside. Everything is audited.
- **Never automatic:**
  - Sources with neither a broker field nor a dedicated index family, which go to **Unresolved** (or switch `discovery.broker_from_index_name` off to decide every broker by hand).
  - Conflicting sources.
- **No guessing.** Broker ownership is never inferred from an application name.

## Process model and resilience

- `systemd` restarts either process on failure. On `SIGTERM`, the API closes live streams within 5 s and the worker finishes its current step (`TimeoutStopSec` 20/45 s).
- **Worker singleton.** `flock` on `data/.worker.lock`. A second copy waits. The kernel drops the lock if the process dies.
- **Scan lock.** `flock` on `data/.scan.lock`, shared by the API (manual scan) and the worker (scheduled discovery). It is released when the scan's transaction ends.
- **Database errors.** The worker keeps running and records the outage as an incident after recovery.
- **Restart recovery.** All state is in SQLite. A restarted process continues where it stopped: no duplicate incidents (partial unique index) and no lost history. This was verified by killing and restarting the server during the browser test.
