# Elasticsearch Integration

The platform is a **read-only** client of the existing Elasticsearch 7.14.0 cluster.

## 1. What the platform sends to Elasticsearch

| Call | Used for | Bounded by |
|---|---|---|
| `GET /` | connectivity/version check (every heartbeat cycle, System Health) | — |
| `GET /_cat/indices` | Index Inventory | open indices only; hidden `.` indices excluded by default |
| `GET /<index>/_mapping` | field discovery and role resolution | cached 60 s (UI) / 10 min (engine) |
| `POST /<pattern>/_search` (size 0, composite agg) | investigation and discovery | **always** a `range` filter on the resolved date field; composite pages of 250 buckets; total budget `ES_MAX_COMPOSITE_BUCKETS` (5000) |
| `POST /<pattern>/_search` (size ≤ 50, sorted) | heartbeat polling | range = last max(2×timeout, 3×poll, 120 s); first poll looks back 15 min, then (once) `heartbeat.initial_lookback_hours` |
| `POST /<index>/_search` (size ≤ 100) | Index Inventory document browser | window ≤ 7 days, default 1 hour |
| `POST /_msearch` (min/max aggs) | earliest/latest document per index | top-level min/max (served from index metadata) |

There is **no code path that writes** (no index, update, delete, bulk, reindex, settings or template calls). Indices without a usable `date` timestamp field are listed in the inventory but **never scanned**.

The Python client is `elasticsearch==7.17.12`, the 7.x line that is wire-compatible with 7.14 servers.

## 2. Credentials and a read-only role

Check whether security is enabled (the pre-flight script does this):

```bash
curl -s http://127.0.0.1:9200/_xpack?filter_path=features.security
```

**If security is enabled**, create a dedicated user (run by an Elasticsearch administrator):

```bash
curl -u elastic -X POST 'http://127.0.0.1:9200/_security/role/heartbeat_platform_read' \
  -H 'Content-Type: application/json' -d '{
    "cluster": ["monitor"],
    "indices": [{ "names": ["*"], "privileges": ["read", "view_index_metadata", "monitor"] }]
  }'
curl -u elastic -X POST 'http://127.0.0.1:9200/_security/user/heartbeat_platform' \
  -H 'Content-Type: application/json' -d '{
    "password": "<generate-a-strong-password>",
    "roles": ["heartbeat_platform_read"],
    "full_name": "Modern Algos heartbeat platform (read-only)"
  }'
```

Narrow `"names"` from `*` to the real log index patterns after Phase 1. Put the user in `.env` as `ES_USERNAME` / `ES_PASSWORD` (or an API key in `ES_API_KEY`).

**If security is disabled** (common on 7.x basic installs), Elasticsearch accepts unauthenticated reads *and writes* from anyone who can reach port 9200. The platform still only reads, but the cluster is not protected by it — keep 9200 closed in the security group and consider enabling security separately.

TLS: set `ES_URL=https://...`, `ES_VERIFY_CERTS=true` and `ES_CA_CERTS=/path/to/ca.crt` if the cluster uses a private CA.

## 3. Field mappings

Nothing is assumed about index structure. For each index the platform flattens the real mapping and resolves **roles** by trying candidates in order:

| Role | Candidates (first present wins) |
|---|---|
| application | `fields.Application`, `fields.application`, `Properties.Application`, `application`, `Application`, `app`, `app.name`, `labels.application`, `service.name` |
| broker | `fields.Broker`, `fields.broker`, `Properties.Broker`, `broker`, `Broker`, `labels.broker` |
| environment | `fields.Environment`, `fields.environment`, `Properties.Environment`, `environment`, `service.environment`, `labels.environment` |
| hostname | `host.name`, `host.hostname`, `host` (when a plain field), `hostname`, `beat.hostname`, `agent.hostname`, `fields.MachineName`, `Properties.MachineName` |
| host_ip | `host.ip`, `fields.HostIp` |
| agent | `agent.name`, `agent.type`, `agent.id`, `agent.version` |
| service / log path / container | `service.name`, `log.file.path`, `source`, `container.name` |
| level | `level`, `log.level`, `Level`, `fields.Level`, `severity` |
| message | `message`, `RenderedMessage`, `log.message`; template: `messageTemplate`, `MessageTemplate` |
| timestamp | `ES_DEFAULT_TIMESTAMP_FIELD` (default `@timestamp`), `timestamp`, `Timestamp` — must be a `date` field |

Text fields are aggregated through their `.keyword` sub-field when one exists; a role whose field is `text` without a keyword sub-field is reported as *unavailable* rather than guessed.

Overrides, most specific first: per application (Applications page) → per broker source rule → global `ES_FIELD_OVERRIDES` JSON → candidates. The UI shows the resolution for every index (Index Inventory → *Mapping & fields*) and for every source (*Field resolution* tab).

## 4. Heartbeat matching

A heartbeat is a document in the application's index pattern where:

* the application field equals the application name (exact keyword match), **and**
* the broker identity field equals the broker's identity value, if the broker source rule has one, **and**
* the host field equals the pinned host, if the application is pinned to a host, **and**
* the message (or message template) contains the expected heartbeat phrase (default `HeartBeat : OK`), using `match_phrase` on text fields or an exact `term` on keyword-only fields.

Freshness uses the **document's timestamp**, not the time the platform polled.

## 5. Verification on the server

None of this has been run against your cluster yet (the build environment cannot reach it). The first verification steps are:

1. `deploy/scripts/preflight.sh` — reachability, version, security, heap.
2. `python -m app.cli.investigate --hours 24` — the Phase-1 report (no database needed).
3. In the UI: **Index Inventory → Refresh from cluster**, then **Source Investigation → Run scan**.
