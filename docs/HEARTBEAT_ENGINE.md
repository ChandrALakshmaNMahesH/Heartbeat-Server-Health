# Heartbeat Engine

Runs inside `ma-heartbeat-worker` (`app/monitoring/engine.py`). It ticks every second and polls each application whose own poll interval has elapsed.

## Defaults (all configurable)

| Setting | Default | Where to change |
|---|---|---|
| Poll interval | 10 s | application → broker → Settings `heartbeat.default_poll_interval_seconds` |
| Timeout | 30 s | application → broker → `heartbeat.default_timeout_seconds` |
| Expected message | `HeartBeat : OK` | application → broker → `heartbeat.default_message` |
| Timezone (display/schedules) | Asia/Kolkata | application → broker → `heartbeat.default_timezone` |
| Internal timestamps | UTC | fixed |
| Future-skew tolerance | 60 s | `heartbeat.future_skew_seconds` |
| First-poll look-back | 15 min, then once up to 24 h | `heartbeat.initial_lookback_hours` |

The most specific non-empty value wins (application, then broker, then global).

## One poll

1. Resolve the index pattern and fields (application overrides → broker source rule → mapping candidates).
2. Query the newest ≤ 50 heartbeat documents in `[now − lookback, now + skew]`, filtered by application name, broker identity (if the rule has one), pinned host (if any) and the heartbeat phrase.
3. Drop events timestamped beyond `now + skew` (clock-skewed shippers) and duplicates with an identical timestamp.
4. Insert each distinct event timestamp as a `HEARTBEAT` event (`ON CONFLICT DO NOTHING`).
5. `last_heartbeat_at = max(previous, newest event)`: delayed or out-of-order events are recorded, but can never move the last heartbeat backwards.
6. Evaluate the status and apply transitions.

## Status rules

| Status | Condition |
|---|---|
| `PENDING_APPROVAL` | application not approved |
| `DISABLED` | application or its broker disabled |
| `UNKNOWN` | no valid heartbeat ever received; **or** outside the monitoring schedule (unless an incident is already open); **or** within the first *timeout* seconds of a schedule window |
| `HEALTHY` | `now − last_heartbeat_at ≤ timeout` (**event time**, not poll time) |
| `UNHEALTHY` | a heartbeat was received before, and `now − last_heartbeat_at > timeout` inside the schedule |

An application that has never sent a heartbeat is never shown as HEALTHY.

## Transitions

* → `UNHEALTHY` (shown as **DOWN**): one `HEARTBEAT_TIMEOUT` incident (dedup key `hb_timeout:<app>`). Further polls only update `last_updated_at`.
* `UNHEALTHY` → `HEALTHY` (shown as **UP**): the incident is resolved (duration stored) and one resolved `HEARTBEAT_RECOVERY` record is linked to it.
* `UNHEALTHY` → `DISABLED`/`UNKNOWN`: the incident is resolved with a note.
* Every change writes a `STATUS_CHANGE` event — these drive history, timelines and availability.

## Monitoring infrastructure failures vs application failures

| Failure | Behaviour |
|---|---|
| Elasticsearch unreachable / timing out / 5xx / auth failure | statuses are **frozen**; `last_error` is set on due applications; one `ELASTICSEARCH_CONNECTION_FAILURE` alert; on reconnect the alert resolves and an informational recovery is recorded. If an application really stopped during the outage, the next successful poll sees the true last heartbeat and marks it UNHEALTHY. |
| Query rejected (bad field, 4xx) or index pattern matching no indices | treated as a **monitoring configuration error** for that application: status unchanged, `last_error` + one `MONITOR_ERROR` event (not repeated every poll), visible on Heartbeat Monitoring. |
| Database (SQLite file) unusable, e.g. disk full | the worker keeps running and records a `DATABASE_CONNECTION_FAILURE` incident with the outage duration after recovery. |
| Engine exception 3× in a row | `MONITORING_WORKER_FAILURE` alert; resolves on the next success. |
| Worker process dead | the API watchdog records `MONITORING_WORKER_FAILURE` after `WORKER_STALE_AFTER_SECONDS` (90); the dashboard shows "Monitoring engine: Stopped" and cards show "Paused". |

## Restart recovery

All state (`heartbeat_states`, open incidents, events) is in the SQLite file. A restarted worker continues from it: no duplicate incidents (partial unique index), no lost history. A lock file (`flock`) prevents two workers from running at once.

## Schedules

A schedule has days of week, start/end time and a timezone; an end earlier than the start is an overnight window. Applications inherit the broker's schedule unless they have their own; no schedule means 24×7.

## Availability

Computed from persisted `STATUS_CHANGE` events: `availability % = healthy time ÷ (healthy + unhealthy)`. UNKNOWN, DISABLED and pre-monitoring time are reported separately and excluded. "Estimated missed heartbeats" = unhealthy seconds ÷ poll interval (an estimate, labelled as such). Ranges: 24 h, 7 d, 30 d or custom (≤ 93 days).

## Defaults (Settings → Heartbeat)

| Setting | Default | Meaning |
|---|---|---|
| `heartbeat.expected_interval_seconds` | 30 | how often applications are expected to log `HeartBeat : OK` (shown on cards) |
| `heartbeat.default_timeout_seconds` | 30 | DOWN after this long without a heartbeat |
| `heartbeat.default_poll_interval_seconds` | 10 | how often each application is checked |

Brokers and applications may override poll interval and timeout; empty means "use the platform default", so changing the setting applies everywhere at once. Times are stored in UTC and displayed in Asia/Kolkata (`heartbeat.default_timezone`).

## Capacity

Each poll is one small sorted search (≤ 50 documents, two fields). At a 10 s interval, 50 applications ≈ 5 searches/second, well within a single-node 7.14 cluster's capacity. The engine logs a warning if a cycle takes longer than the poll interval.
