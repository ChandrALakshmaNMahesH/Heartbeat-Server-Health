# API

* **Base path:** `/api/v1`, on the same port as the UI (8090).
* **Interactive reference:** the OpenAPI document is at `/api/openapi.json`, and Swagger UI at `/api/docs`.
* **Authentication:** `Authorization: Bearer <token>` from `POST /api/v1/auth/login`.
* **Errors:** every error has the shape `{"error": {"code", "message", "details"}}`.
* **Times:** ISO-8601 UTC.
* **Lists:** `page`, `page_size` (≤ 200), `sort`, `order`, `q`.

Reports, alerts, clients and versions (2.7.0):

| Endpoint | Who | What |
|---|---|---|
| `GET /notifications?kind=&broker=` | all (viewers: their brokers only) | Reports and alerts sent/recorded |
| `GET /notifications/{id}` | same | One message including its HTML |
| `GET /resource-alerts` | same | Values above the threshold now |
| `GET /notify/config` | admin | Mail configured yes/no, sender, security (never host or password) |
| `POST /notify/test` `{to?}` | admin | Send a test email |
| `POST /reports/send-now` `{target: "ADMIN" or broker code}` | admin | Send a report now |
| `GET /brokers/{id}/clients?q=` | broker access | Client codes found in the logs |
| `GET /brokers/{id}/clients/{code}/logs?days=&app=` | broker access | Log lines of one client (read from Elasticsearch, latest 300) |
| `POST /log-patterns/test` | admin | Try a client-code / version pattern on recent logs |
| `GET /versions` | all (viewers: reference + their brokers) | Version matrix, reference column first |
| `GET /versions/history?broker=&application=` | same | Version history |
| `POST /versions` | admin | Record a version by hand |

## Live updates — `GET /api/v1/stream`

This endpoint returns `text/event-stream` (Server-Sent Events). Send the `Authorization` header; the browser client uses `fetch` with streaming, not `EventSource`, so the token never appears in a URL.

```
retry: 3000

event: snapshot
data: {"elasticsearch":"UP","elasticsearch_down_since":null,"worker":"RUNNING","last_cycle_at":"…",
       "defaults":{"expected_interval_seconds":30,"timeout_seconds":30,"poll_interval_seconds":10,"display_timezone":"Asia/Kolkata"},
       "brokers":[{"id":1,"code":"KEDIA","name":"KEDIA","enabled":true,"total":5,"up":4,"down":1,"unknown":0,"disabled":0,"last_activity_at":"…"}],
       "applications":[{"id":3,"name":"AT_Trades","broker_id":1,"status":"UP","last_heartbeat_at":"…","last_status_change_at":"…",
                        "host":"ip-10-20-1-15","expected_interval_seconds":30,"timeout_seconds":30,"poll_interval_seconds":10,
                        "monitoring":"Active","reason":"Last heartbeat 4s ago (timeout 30s)","error":null}],
       "pending_unresolved":0,"sent_at":"…"}

event: ping
data: {"last_cycle_at":"…","sent_at":"…"}
```

**When events are sent:**

- `snapshot` is sent on connect, and again only when something shown on the dashboard changed. The server checks every `SSE_CHECK_SECONDS`.
- `ping` is sent every `SSE_KEEPALIVE_SECONDS` when nothing changed.
- `auth` is sent, and the stream closes, when the account is deactivated or its sessions are revoked. The server re-checks every 30 s.
- `error` means the database was momentarily unavailable; the stream continues.

**Contents and access:**

- Brokers and applications are filtered by the caller's broker access.
- `status` is one of `UP | DOWN | UNKNOWN | DISABLED`.
- The stream contains no Elasticsearch address, credentials or query details.

**Error responses:**

- `401` without a valid token.
- `503 too_many_streams` above `SSE_MAX_CONNECTIONS`.

## Application history — `GET /api/v1/applications/{id}/activity?days=1|7|30|90`

Reads the application's past logs directly from Elasticsearch (read-only), using the same index pattern, application field and broker filter as monitoring, so another broker's logs are never included. Returns `timeline` (one bucket per hour for 1/7 days, per day for 30/90 days, in the display timezone, with `logs` and `heartbeats` counts), `totals`, `levels`, `first_seen_at` (earliest log line of any age), `last_log_at`, `last_heartbeat_at`, `recent_logs` (latest 50 non-heartbeat lines) and `recent_heartbeats` (latest 10). 404 outside the caller's broker access; 503 if Elasticsearch is unavailable.

## Endpoints


### Authentication

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/auth/change-password` | Change Password |
| POST | `/api/v1/auth/login` | Login |
| POST | `/api/v1/auth/logout` | Logout |
| GET | `/api/v1/auth/me` | Me |

### Live updates

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/stream` | Live dashboard updates (text/event-stream) |

### Monitoring

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/monitoring/applications` | Application States |
| GET | `/api/v1/monitoring/applications/{app_id}` | Application Monitoring |
| GET | `/api/v1/monitoring/applications/{app_id}/history` | Application History |
| GET | `/api/v1/monitoring/brokers/{broker_id}` | Broker Monitoring |
| GET | `/api/v1/monitoring/overview` | Overview |

### Brokers

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/brokers` | List Brokers |
| POST | `/api/v1/brokers` | Create Broker |
| DELETE | `/api/v1/brokers/{broker_id}` | Delete Broker |
| GET | `/api/v1/brokers/{broker_id}` | Get Broker |
| PUT | `/api/v1/brokers/{broker_id}` | Update Broker |
| GET | `/api/v1/brokers/{broker_id}/applications` | Broker Applications |
| POST | `/api/v1/brokers/{broker_id}/disable` | Disable Broker |
| POST | `/api/v1/brokers/{broker_id}/enable` | Enable Broker |
| GET | `/api/v1/brokers/{broker_id}/hosts` | Broker Hosts |
| GET | `/api/v1/brokers/{broker_id}/sources` | Broker Source Mappings |

### Applications

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/applications` | List Applications |
| POST | `/api/v1/applications` | Create Application |
| DELETE | `/api/v1/applications/{app_id}` | Delete Application |
| GET | `/api/v1/applications/{app_id}` | Get Application |
| PUT | `/api/v1/applications/{app_id}` | Update Application |
| POST | `/api/v1/applications/{app_id}/disable` | Disable Application |
| POST | `/api/v1/applications/{app_id}/enable` | Enable Application |
| GET | `/api/v1/applications/{app_id}/source-logs` | Application Source Logs |

### Hosts

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/hosts` | List Hosts |
| POST | `/api/v1/hosts` | Create Host |
| DELETE | `/api/v1/hosts/{host_id}` | Delete Host |
| GET | `/api/v1/hosts/{host_id}` | Get Host |
| PUT | `/api/v1/hosts/{host_id}` | Update Host |

### Discovery

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/discovery` | List Discoveries |
| GET | `/api/v1/discovery/runs` | Discovery Runs |
| POST | `/api/v1/discovery/scan` | Scan Now |
| GET | `/api/v1/discovery/{record_id}` | Get Discovery |
| POST | `/api/v1/discovery/{record_id}/approve` | Approve Discovery |
| POST | `/api/v1/discovery/{record_id}/reject` | Reject Discovery |

### Sources & Investigation

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/sources/indices` | List Indices |
| GET | `/api/v1/sources/indices/{name}/documents` | Index Documents |
| GET | `/api/v1/sources/indices/{name}/mappings` | Index Mappings |
| GET | `/api/v1/sources/inventory` | Inventory |
| GET | `/api/v1/sources/investigations` | List Investigations |
| POST | `/api/v1/sources/investigations/scan` | Scan |
| GET | `/api/v1/sources/investigations/{source_id}` | Get Investigation |
| POST | `/api/v1/sources/investigations/{source_id}/ignore` | Ignore Source |
| GET | `/api/v1/sources/mappings` | List Mappings |
| POST | `/api/v1/sources/mappings` | Create Mapping |
| PUT | `/api/v1/sources/mappings/{mapping_id}` | Update Mapping |
| POST | `/api/v1/sources/mappings/{mapping_id}/confirm` | Confirm Mapping |
| GET | `/api/v1/sources/scans` | Scan Runs |

### Alerts

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/alerts` | Active Alerts |
| GET | `/api/v1/alerts/history` | Alert History |
| GET | `/api/v1/alerts/{alert_id}` | Get Alert |
| POST | `/api/v1/alerts/{alert_id}/acknowledge` | Acknowledge |

### Settings & Schedules

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/schedules` | List Schedules |
| POST | `/api/v1/schedules` | Create Schedule |
| DELETE | `/api/v1/schedules/{schedule_id}` | Delete Schedule |
| PUT | `/api/v1/schedules/{schedule_id}` | Update Schedule |
| GET | `/api/v1/settings` | List Settings |
| PUT | `/api/v1/settings/{key}` | Update Setting |

### Users & Audit

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/audit-logs` | Audit Logs |
| GET | `/api/v1/roles` | Roles |
| GET | `/api/v1/users` | List Users |
| POST | `/api/v1/users` | Create User |
| DELETE | `/api/v1/users/{user_id}` | Delete User |
| GET | `/api/v1/users/{user_id}` | Get User |
| PUT | `/api/v1/users/{user_id}` | Update User |

### System

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/health` | Liveness |
| GET | `/api/v1/health/system` | System Health |
| GET | `/api/v1/system/status` | System Status |

## Permissions

Each endpoint checks a permission, and broker-owned data is filtered by the caller's broker access on the server. Objects outside the caller's scope return **404**. See [SECURITY.md](SECURITY.md) for the role matrix.

`GET /api/v1/health` is the only unauthenticated endpoint besides login. It returns `{"status":"ok","version":"2.0.0"}` and is used by `healthcheck.sh`.

## Server Health (2.5.0, Prometheus)

| Method | Path | Who | Returns |
|---|---|---|---|
| GET | `/api/v1/brokers/{id}/server-health?range=1h\|6h\|24h\|7d` | anyone who can see the broker | the servers linked to the broker: `up`, CPU (total/user/system), memory (total/used/available/cached), swap or page file, storage total and per drive (used/free/busy), network and disk rates, IOPS, TCP connections, processes, threads, network errors (1 h), link speed, uptime, and chart series (cpu, memory, net_in, net_out, disk_read, disk_write). Opaque server id + name only — never the Prometheus target address. Cached 10 s. 503 if Prometheus is unreachable. |
| GET | `/api/v1/servers` | admins (`settings.manage`) | every server Prometheus scrapes with windows_exporter or node_exporter, its host name, UP/DOWN and linked broker |

Links: setting `metrics.server_brokers` (`{"<server id>": "MODERNALGOS"}`); optional names: `metrics.server_names`.
