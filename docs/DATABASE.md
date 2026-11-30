# Database

One **SQLite** file: `/opt/modern-algos-heartbeat-platform/data/heartbeat.db`. It is owned by `ma-heartbeat` with mode 640, and opened in WAL mode with `busy_timeout` and foreign keys enabled.

This is separate from, and never touches, the existing heartbeat components' SQLite database or any other data on the server.

The schema is managed only by **Alembic** (`backend/migrations`). Timestamps are stored as UTC, and the application always works with timezone-aware UTC values (`UTCDateTime` type). Integer ids use `AUTOINCREMENT`, so the id of a deleted row (for example a deleted user) is never reused.

## Tables

| Table | Purpose |
|---|---|
| `roles` | The four roles (seeded by migration 0001) |
| `users` | Accounts: bcrypt hash, lockout counters, `token_version` for revocation |
| `user_broker_access` | Which brokers a non-Super-Admin user may see, with a per-broker *can approve* flag |
| `brokers` | Broker definition; poll and timeout overrides (NULL = platform default) |
| `broker_sources` | Where a broker's logs are: index pattern, optional identity field/value, field overrides |
| `hosts` | Servers observed in logs, or added manually |
| `host_source_mappings` | Links between hosts, observed sources and applications |
| `applications` | Monitored applications; **unique (broker_id, name)** |
| `heartbeat_states` | Current status per application (survives restarts) |
| `heartbeat_events` | `HEARTBEAT` (one per distinct event time), `STATUS_CHANGE`, `MONITOR_ERROR` |
| `source_investigations` | One row per observed log source (index × application × host × broker value × environment) |
| `source_mappings` | Source → broker proposal and confirmation, with who and when |
| `discovery_records` | Discovery findings and their approval state |
| `scan_runs` | History of investigation and discovery scans |
| `alerts` | Incidents and platform events (shown in the UI); **at most one OPEN per `dedup_key`** |
| `monitoring_schedules` | Market-hours style windows |
| `system_settings` | Runtime settings (heartbeat defaults, discovery, retention) |
| `audit_logs` | Who did what, when, and from which address |
| `worker_status` | Liveness and last result of each worker loop |

There are no email or notification tables. Phase 1 has no email.

## Integrity guarantees used by the engine

* `uq_applications_broker_id_name` allows the same application name under different brokers, never twice under one.
* `uq_heartbeat_events_app_hb_ts` is a partial unique index on `(application_id, event_ts) WHERE event_type='HEARTBEAT'`. Duplicate Elasticsearch documents are inserted with `INSERT … ON CONFLICT DO NOTHING`.
* `uq_alerts_open_dedup` is a partial unique index on `dedup_key WHERE status='OPEN'`, so one failure period gives one incident.
* Deleting a broker cascades to its applications, source rules, states and events. Observed sources and hosts are kept but unassigned, and incidents are kept for audit.

## Volume and retention

* **Raw `HEARTBEAT` events.** There is about one row per heartbeat: roughly 2,880 per application per day at a 30 s heartbeat. They are purged after `retention.heartbeat_event_days` (30).
* **Kept for good.** Status changes, incidents and audit records are kept, so availability history is preserved.
* **Size.** As an example, 50 applications × 30 days ≈ 4.3 M small rows ≈ 0.6–0.9 GB.

## Migrations

```bash
cd /opt/modern-algos-heartbeat-platform/current/backend
sudo -u ma-heartbeat env ENV_FILE=/opt/modern-algos-heartbeat-platform/.env ../venv/bin/alembic current
sudo -u ma-heartbeat env ENV_FILE=/opt/modern-algos-heartbeat-platform/.env ../venv/bin/alembic upgrade head
```

Release 2.0.0 has one revision, `0001`. The tests run the following against a fresh SQLite file:

1. `upgrade head`.
2. `alembic check`, which confirms the models and migrations are identical.
3. `downgrade base`.
4. `upgrade head` again.

## Backup and restore

See [BACKUP_RESTORE.md](BACKUP_RESTORE.md). The backup is an online, consistent, integrity-checked single file.

## Column reference

_Generated from the ORM metadata that the migration was produced from._


#### `monitoring_schedules`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| name | VARCHAR(128) | no | unique |
| description | TEXT | yes |  |
| timezone | VARCHAR(64) | no |  |
| days_of_week | JSON | no |  |
| start_time | TIME | yes |  |
| end_time | TIME | yes |  |
| is_24x7 | BOOLEAN | no |  |
| enabled | BOOLEAN | no |  |
| created_at | DATETIME (UTC) | no |  |
| updated_at | DATETIME (UTC) | no |  |

#### `roles`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| name | VARCHAR(32) | no | unique |
| description | VARCHAR(255) | no |  |
| permissions | JSON | no |  |

#### `scan_runs`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| kind | VARCHAR(32) | no |  |
| status | VARCHAR(16) | no |  |
| started_at | DATETIME (UTC) | no |  |
| finished_at | DATETIME (UTC) | yes |  |
| params | JSON | no |  |
| summary | JSON | no |  |
| error | TEXT | yes |  |
| triggered_by | VARCHAR(64) | yes |  |

*INDEX ix_scan_runs_kind (kind)*

#### `system_settings`

| Column | Type | Null | Notes |
|---|---|---|---|
| key | VARCHAR(128) | no | PK |
| value | JSON | yes |  |
| description | TEXT | yes |  |
| updated_by | VARCHAR(64) | yes |  |
| updated_at | DATETIME (UTC) | no |  |

#### `worker_status`

| Column | Type | Null | Notes |
|---|---|---|---|
| name | VARCHAR(64) | no | PK |
| status | VARCHAR(16) | no |  |
| started_at | DATETIME (UTC) | yes |  |
| last_heartbeat_at | DATETIME (UTC) | yes |  |
| last_success_at | DATETIME (UTC) | yes |  |
| last_error | TEXT | yes |  |
| last_error_at | DATETIME (UTC) | yes |  |
| details | JSON | no |  |

#### `brokers`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| code | VARCHAR(32) | no | unique |
| name | VARCHAR(128) | no | unique |
| environment | VARCHAR(32) | no |  |
| description | TEXT | yes |  |
| default_heartbeat_message | VARCHAR(255) | no |  |
| poll_interval_seconds | INTEGER | yes |  |
| timeout_seconds | INTEGER | yes |  |
| timezone | VARCHAR(64) | no |  |
| schedule_id | INTEGER | yes | → monitoring_schedules.id (SET NULL) |
| enabled | BOOLEAN | no |  |
| created_by | VARCHAR(64) | yes |  |
| created_at | DATETIME (UTC) | no |  |
| updated_at | DATETIME (UTC) | no |  |

#### `users`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| username | VARCHAR(64) | no | unique |
| email | VARCHAR(255) | yes |  |
| full_name | VARCHAR(128) | yes |  |
| password_hash | VARCHAR(255) | no |  |
| role_id | INTEGER | no | → roles.id (RESTRICT) |
| is_active | BOOLEAN | no |  |
| token_version | INTEGER | no |  |
| failed_login_attempts | INTEGER | no |  |
| locked_until | DATETIME (UTC) | yes |  |
| last_login_at | DATETIME (UTC) | yes |  |
| must_change_password | BOOLEAN | no |  |
| created_at | DATETIME (UTC) | no |  |
| updated_at | DATETIME (UTC) | no |  |

#### `audit_logs`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| user_id | INTEGER | yes | → users.id (SET NULL) |
| username | VARCHAR(64) | yes |  |
| action | VARCHAR(64) | no |  |
| entity_type | VARCHAR(64) | yes |  |
| entity_id | VARCHAR(64) | yes |  |
| details | JSON | no |  |
| ip_address | VARCHAR(64) | yes |  |
| created_at | DATETIME (UTC) | no |  |

*INDEX ix_audit_logs_action (action)*

*INDEX ix_audit_logs_created_at (created_at)*

*INDEX ix_audit_logs_entity_type (entity_type)*

*INDEX ix_audit_logs_user_id (user_id)*

#### `broker_sources`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| broker_id | INTEGER | no | → brokers.id (CASCADE) |
| index_pattern | VARCHAR(255) | no |  |
| identity_field | VARCHAR(255) | yes |  |
| identity_value | VARCHAR(255) | yes |  |
| application_field | VARCHAR(255) | yes |  |
| host_field | VARCHAR(255) | yes |  |
| message_field | VARCHAR(255) | yes |  |
| timestamp_field | VARCHAR(255) | yes |  |
| environment_field | VARCHAR(255) | yes |  |
| description | TEXT | yes |  |
| enabled | BOOLEAN | no |  |
| created_at | DATETIME (UTC) | no |  |
| updated_at | DATETIME (UTC) | no |  |

*INDEX ix_broker_sources_broker_id (broker_id)*

#### `hosts`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| hostname | VARCHAR(255) | no | unique |
| display_name | VARCHAR(255) | yes |  |
| private_ip | VARCHAR(64) | yes |  |
| public_ip | VARCHAR(64) | yes |  |
| ip_addresses | JSON | no |  |
| broker_id | INTEGER | yes | → brokers.id (SET NULL) |
| environment | VARCHAR(32) | yes |  |
| os_name | VARCHAR(128) | yes |  |
| agent_name | VARCHAR(255) | yes |  |
| agent_type | VARCHAR(64) | yes |  |
| agent_id | VARCHAR(128) | yes |  |
| agent_version | VARCHAR(64) | yes |  |
| source_indices | JSON | no |  |
| first_seen_at | DATETIME (UTC) | yes |  |
| last_seen_at | DATETIME (UTC) | yes |  |
| discovery_status | VARCHAR(32) | no |  |
| mapping_status | VARCHAR(32) | no |  |
| notes | TEXT | yes |  |
| enriched_by | VARCHAR(64) | yes |  |
| enriched_at | DATETIME (UTC) | yes |  |
| created_at | DATETIME (UTC) | no |  |
| updated_at | DATETIME (UTC) | no |  |

*INDEX ix_hosts_broker_id (broker_id)*

#### `user_broker_access`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| user_id | INTEGER | no | → users.id (CASCADE) |
| broker_id | INTEGER | no | → brokers.id (CASCADE) |
| can_approve | BOOLEAN | no |  |
| created_at | DATETIME (UTC) | no |  |

*INDEX ix_user_broker_access_broker_id (broker_id)*

*INDEX ix_user_broker_access_user_id (user_id)*

#### `applications`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| broker_id | INTEGER | no | → brokers.id (CASCADE) |
| name | VARCHAR(255) | no |  |
| description | TEXT | yes |  |
| broker_source_id | INTEGER | yes | → broker_sources.id (SET NULL) |
| host_id | INTEGER | yes | → hosts.id (SET NULL) |
| index_pattern | VARCHAR(255) | yes |  |
| application_field | VARCHAR(255) | yes |  |
| host_field | VARCHAR(255) | yes |  |
| message_field | VARCHAR(255) | yes |  |
| timestamp_field | VARCHAR(255) | yes |  |
| expected_heartbeat_message | VARCHAR(255) | yes |  |
| poll_interval_seconds | INTEGER | yes |  |
| timeout_seconds | INTEGER | yes |  |
| schedule_id | INTEGER | yes | → monitoring_schedules.id (SET NULL) |
| timezone | VARCHAR(64) | yes |  |
| enabled | BOOLEAN | no |  |
| approval_status | VARCHAR(24) | no |  |
| discovered | BOOLEAN | no |  |
| created_by | VARCHAR(64) | yes |  |
| created_at | DATETIME (UTC) | no |  |
| updated_at | DATETIME (UTC) | no |  |

*INDEX ix_applications_broker_id (broker_id)*

#### `source_investigations`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| source_key | VARCHAR(64) | no | unique |
| index_name | VARCHAR(255) | no |  |
| index_pattern | VARCHAR(255) | no |  |
| application_name | VARCHAR(255) | yes |  |
| hostname | VARCHAR(255) | yes |  |
| host_ips | JSON | no |  |
| agent_name | VARCHAR(255) | yes |  |
| agent_type | VARCHAR(64) | yes |  |
| agent_id | VARCHAR(128) | yes |  |
| agent_names | JSON | no |  |
| service_name | VARCHAR(255) | yes |  |
| log_path | TEXT | yes |  |
| container | VARCHAR(255) | yes |  |
| broker_value | VARCHAR(255) | yes |  |
| identity_values | JSON | no |  |
| environment | VARCHAR(64) | yes |  |
| levels | JSON | no |  |
| first_seen_at | DATETIME (UTC) | yes |  |
| last_seen_at | DATETIME (UTC) | yes |  |
| document_count | BIGINT | no |  |
| heartbeat_count | BIGINT | yes |  |
| other_count | BIGINT | yes |  |
| sample_document | JSON | yes |  |
| field_resolution | JSON | no |  |
| status | VARCHAR(16) | no |  |
| status_reasons | JSON | no |  |
| mapping_status | VARCHAR(16) | no |  |
| broker_id | INTEGER | yes | → brokers.id (SET NULL) |
| suggested_broker_id | INTEGER | yes | → brokers.id (SET NULL) |
| host_id | INTEGER | yes | → hosts.id (SET NULL) |
| ignored | BOOLEAN | no |  |
| ignored_reason | TEXT | yes |  |
| scan_window_start | DATETIME (UTC) | yes |  |
| scan_window_end | DATETIME (UTC) | yes |  |
| scan_run_id | INTEGER | yes | → scan_runs.id (SET NULL) |
| created_at | DATETIME (UTC) | no |  |
| updated_at | DATETIME (UTC) | no |  |

*INDEX ix_source_investigations_application_name (application_name)*

*INDEX ix_source_investigations_broker_id (broker_id)*

*INDEX ix_source_investigations_broker_value (broker_value)*

*INDEX ix_source_investigations_hostname (hostname)*

*INDEX ix_source_investigations_index_name (index_name)*

*INDEX ix_source_investigations_index_pattern (index_pattern)*

*INDEX ix_source_investigations_last_seen_at (last_seen_at)*

*INDEX ix_source_investigations_status (status)*

#### `alerts`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| dedup_key | VARCHAR(128) | no |  |
| alert_type | VARCHAR(48) | no |  |
| severity | VARCHAR(16) | no |  |
| status | VARCHAR(16) | no |  |
| broker_id | INTEGER | yes | → brokers.id (SET NULL) |
| application_id | INTEGER | yes | → applications.id (SET NULL) |
| source_host | VARCHAR(255) | yes |  |
| title | VARCHAR(255) | no |  |
| description | TEXT | no |  |
| triggered_at | DATETIME (UTC) | no |  |
| last_updated_at | DATETIME (UTC) | no |  |
| resolved_at | DATETIME (UTC) | yes |  |
| acknowledged | BOOLEAN | no |  |
| acknowledged_by | VARCHAR(64) | yes |  |
| acknowledged_at | DATETIME (UTC) | yes |  |
| acknowledgement_note | TEXT | yes |  |
| related_alert_id | INTEGER | yes | → alerts.id (SET NULL) |
| details | JSON | no |  |

*INDEX ix_alerts_alert_type (alert_type)*

*INDEX ix_alerts_application_id (application_id)*

*INDEX ix_alerts_broker_id (broker_id)*

*INDEX ix_alerts_status (status)*

*INDEX ix_alerts_triggered_at (triggered_at)*

*UNIQUE INDEX uq_alerts_open_dedup (dedup_key) WHERE status = 'OPEN'*

#### `discovery_records`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| record_key | VARCHAR(64) | no | unique |
| record_type | VARCHAR(24) | no |  |
| status | VARCHAR(24) | no |  |
| index_pattern | VARCHAR(255) | no |  |
| index_name | VARCHAR(255) | yes |  |
| application_name | VARCHAR(255) | no |  |
| hostname | VARCHAR(255) | yes |  |
| broker_value | VARCHAR(255) | yes |  |
| environment | VARCHAR(64) | yes |  |
| suggested_broker_id | INTEGER | yes | → brokers.id (SET NULL) |
| assigned_broker_id | INTEGER | yes | → brokers.id (SET NULL) |
| source_investigation_id | INTEGER | yes | → source_investigations.id (SET NULL) |
| application_id | INTEGER | yes | → applications.id (SET NULL) |
| first_seen_at | DATETIME (UTC) | yes |  |
| last_seen_at | DATETIME (UTC) | yes |  |
| seen_count | INTEGER | no |  |
| sample_document | JSON | yes |  |
| identification_status | VARCHAR(16) | yes |  |
| identification_reasons | JSON | no |  |
| reviewed_by | VARCHAR(64) | yes |  |
| reviewed_at | DATETIME (UTC) | yes |  |
| rejection_reason | TEXT | yes |  |
| scan_run_id | INTEGER | yes | → scan_runs.id (SET NULL) |
| created_at | DATETIME (UTC) | no |  |
| updated_at | DATETIME (UTC) | no |  |

*INDEX ix_discovery_records_application_name (application_name)*

*INDEX ix_discovery_records_status (status)*

#### `heartbeat_events`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| application_id | INTEGER | no | → applications.id (CASCADE) |
| event_type | VARCHAR(24) | no |  |
| event_ts | DATETIME (UTC) | no |  |
| from_status | VARCHAR(24) | yes |  |
| to_status | VARCHAR(24) | yes |  |
| hostname | VARCHAR(255) | yes |  |
| details | JSON | no |  |
| created_at | DATETIME (UTC) | no |  |

*INDEX ix_heartbeat_events_app_type_ts (application_id, event_type, event_ts)*

*UNIQUE INDEX uq_heartbeat_events_app_hb_ts (application_id, event_ts) WHERE event_type = 'HEARTBEAT'*

#### `heartbeat_states`

| Column | Type | Null | Notes |
|---|---|---|---|
| application_id | INTEGER | no | PK, → applications.id (CASCADE) |
| status | VARCHAR(24) | no |  |
| status_reason | TEXT | yes |  |
| last_heartbeat_at | DATETIME (UTC) | yes |  |
| last_heartbeat_host | VARCHAR(255) | yes |  |
| last_poll_at | DATETIME (UTC) | yes |  |
| last_successful_poll_at | DATETIME (UTC) | yes |  |
| last_status_change_at | DATETIME (UTC) | yes |  |
| last_error | TEXT | yes |  |
| last_error_at | DATETIME (UTC) | yes |  |
| consecutive_errors | INTEGER | no |  |
| in_schedule | BOOLEAN | no |  |
| updated_at | DATETIME (UTC) | no |  |

*INDEX ix_heartbeat_states_status (status)*

#### `host_source_mappings`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| host_id | INTEGER | no | → hosts.id (CASCADE) |
| source_investigation_id | INTEGER | yes | → source_investigations.id (CASCADE) |
| application_id | INTEGER | yes | → applications.id (SET NULL) |
| index_pattern | VARCHAR(255) | yes |  |
| created_at | DATETIME (UTC) | no |  |

*INDEX ix_host_source_mappings_application_id (application_id)*

*INDEX ix_host_source_mappings_host_id (host_id)*

*INDEX ix_host_source_mappings_source_investigation_id (source_investigation_id)*

#### `source_mappings`

| Column | Type | Null | Notes |
|---|---|---|---|
| id | INTEGER | no | PK |
| source_investigation_id | INTEGER | no | → source_investigations.id (CASCADE) |
| broker_id | INTEGER | no | → brokers.id (CASCADE) |
| status | VARCHAR(16) | no |  |
| notes | TEXT | yes |  |
| proposed_by | VARCHAR(64) | yes |  |
| proposed_at | DATETIME (UTC) | no |  |
| confirmed_by | VARCHAR(64) | yes |  |
| confirmed_at | DATETIME (UTC) | yes |  |
| updated_by | VARCHAR(64) | yes |  |
| updated_at | DATETIME (UTC) | no |  |

*INDEX ix_source_mappings_broker_id (broker_id)*

*INDEX ix_source_mappings_source_investigation_id (source_investigation_id)*
