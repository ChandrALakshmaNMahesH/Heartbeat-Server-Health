export type AppStatus = "HEALTHY" | "UNHEALTHY" | "UNKNOWN" | "DISABLED" | "PENDING_APPROVAL";
export type SourceStatus = "CONFIRMED" | "PROBABLE" | "UNRESOLVED" | "CONFLICTING" | "IGNORED";
export type Role = "SUPER_ADMIN" | "BROKER_ADMIN" | "OPERATOR" | "VIEWER";

export interface Page<T> { items: T[]; total: number; page: number; page_size: number; [k: string]: unknown }
export interface Ref { id: number; code: string; name: string }

export interface Me {
  id: number; username: string; email: string | null; full_name: string | null; role: Role;
  permissions: string[]; brokers: Ref[]; must_change_password: boolean;
  broker_access: { broker_id: number; can_approve: boolean }[];
}

export interface BrokerSource {
  id?: number; index_pattern: string; identity_field: string | null; identity_value: string | null;
  application_field: string | null; host_field: string | null; message_field: string | null;
  timestamp_field: string | null; environment_field: string | null; description: string | null; enabled: boolean;
}

export interface Schedule {
  id: number; name: string; description: string | null; timezone: string; days_of_week: number[];
  start_time: string | null; end_time: string | null; is_24x7: boolean; enabled: boolean;
}

export interface Broker {
  id: number; code: string; name: string; environment: string; description: string | null;
  default_heartbeat_message: string; poll_interval_seconds: number | null; timeout_seconds: number | null; timezone: string;
  schedule_id: number | null; schedule: Schedule | null;
  enabled: boolean; sources: BrokerSource[]; created_by: string | null; created_at: string; updated_at: string;
  applications?: number; hosts?: number; open_alerts?: number; health?: string; status_counts?: Record<string, number>;
}

export interface HeartbeatState {
  status: AppStatus; status_reason: string | null; last_heartbeat_at: string | null; last_heartbeat_host: string | null;
  last_poll_at: string | null; last_successful_poll_at: string | null; last_status_change_at: string | null;
  last_error: string | null; last_error_at: string | null; consecutive_errors: number; in_schedule: boolean;
  heartbeat_age_seconds: number | null;
}

export interface Application {
  id: number; broker_id: number; broker: Ref; name: string; description: string | null;
  broker_source_id: number | null; host_id: number | null; host: { id: number; hostname: string; private_ip: string | null } | null;
  index_pattern: string | null; application_field: string | null; host_field: string | null; message_field: string | null;
  timestamp_field: string | null; expected_heartbeat_message: string | null; poll_interval_seconds: number | null;
  timeout_seconds: number | null; schedule_id: number | null; schedule: Schedule | null; timezone: string | null;
  enabled: boolean; approval_status: string; discovered: boolean; created_by: string | null; created_at: string;
  effective: { poll_interval_seconds: number | null; timeout_seconds: number | null; heartbeat_message: string; timezone: string; index_pattern: string | null };
  state: HeartbeatState | null;
  source_hosts?: { id: number; hostname: string; private_ip: string | null }[];
}

export interface Host {
  id: number; hostname: string; hostname_key: string; private_ip: string | null; public_ip: string | null;
  ip_addresses: string[]; broker_id: number | null; broker: Ref | null; environment: string | null; os_name: string | null;
  agent_name: string | null; agent_type: string | null; agent_id: string | null; agent_version: string | null;
  source_indices: string[]; first_seen_at: string | null; last_seen_at: string | null; discovery_status: string;
  mapping_status: string; notes: string | null; enriched_by: string | null; enriched_at: string | null;
  applications?: { id: number; name: string; broker_id: number }[]; source_count?: number; sources?: Source[];
}

export interface Source {
  id: number; index_name: string; index_pattern: string; application_name: string | null; hostname: string | null;
  host_ips: string[]; agent_name: string | null; agent_names: string[]; agent_type: string | null; agent_id: string | null;
  service_name: string | null; log_path: string | null; container: string | null; broker_value: string | null;
  identity_values: Record<string, string | null>; environment: string | null; levels: Record<string, number>;
  first_seen_at: string | null; last_seen_at: string | null; document_count: number; heartbeat_count: number | null;
  other_count: number | null; status: SourceStatus; status_reasons: string[]; mapping_status: string;
  broker_id: number | null; broker: Ref | null; suggested_broker_id: number | null; suggested_broker: Ref | null;
  host_id: number | null; ignored: boolean; ignored_reason: string | null; scan_window_start: string | null;
  scan_window_end: string | null; updated_at: string; latest_message: string | null;
  sample_document?: { _index: string; _id: string; _source: Record<string, unknown> } | null;
  field_resolution?: Record<string, { field: string; type: string; agg_field: string | null } | null>;
  mappings?: SourceMappingRec[]; host?: Host | null; same_application_sources?: Source[];
}

export interface SourceMappingRec {
  id: number; source_investigation_id: number; broker_id: number; broker: Ref; status: string; notes: string | null;
  proposed_by: string | null; proposed_at: string; confirmed_by: string | null; confirmed_at: string | null;
  updated_by: string | null; updated_at: string; source: Source | null;
}

export interface Discovery {
  id: number; record_type: string; status: string; index_pattern: string; index_name: string | null;
  application_name: string; hostname: string | null; broker_value: string | null; environment: string | null;
  suggested_broker_id: number | null; suggested_broker: Ref | null; assigned_broker_id: number | null; assigned_broker: Ref | null;
  source_investigation_id: number | null; application_id: number | null; first_seen_at: string | null; last_seen_at: string | null;
  seen_count: number; identification_status: string | null; identification_reasons: string[]; reviewed_by: string | null;
  reviewed_at: string | null; rejection_reason: string | null; created_at: string;
  sample_document?: { _index: string; _id: string; _source: Record<string, unknown> } | null;
}

export interface Alert {
  id: number; alert_type: string; severity: "CRITICAL" | "WARNING" | "INFO"; status: "OPEN" | "RESOLVED";
  broker_id: number | null; broker: Ref | null; application_id: number | null; application: { id: number; name: string } | null;
  source_host: string | null; title: string; description: string; triggered_at: string; last_updated_at: string;
  resolved_at: string | null; acknowledged: boolean; acknowledged_by: string | null; acknowledged_at: string | null;
  acknowledgement_note: string | null; related_alert_id: number | null;
  details: Record<string, unknown>; duration_seconds: number;
  related?: Alert[];
}

export interface HeartbeatEvent {
  id: number; application_id: number; event_type: string; event_ts: string; from_status: string | null;
  to_status: string | null; hostname: string | null; details: Record<string, unknown>; created_at: string;
}

export interface Segment { status: string; start: string; end: string; duration_seconds: number }

export interface Availability {
  healthy_seconds: number; unhealthy_seconds: number; unknown_seconds: number; disabled_seconds: number; no_data_seconds: number;
  availability_percent: number | null; downtime_seconds: number; estimated_missed_heartbeats: number; start: string; end: string;
  recoveries: number; heartbeats_received: number; incident_count: number;
  incidents: { id: number; triggered_at: string; resolved_at: string | null; status: string; duration_seconds: number }[];
}

export interface ScanRun {
  id: number; kind: string; status: string; started_at: string; finished_at: string | null; params: Record<string, unknown>;
  summary: Record<string, any>; error: string | null; triggered_by: string | null;
}

export interface User {
  id: number; username: string; email: string | null; full_name: string | null; role: Role; is_active: boolean;
  last_login_at: string | null; locked: boolean; must_change_password: boolean;
  broker_access: { broker_id: number; can_approve: boolean }[]; grants?: string[]; created_at: string;
}

export interface AuditLog {
  id: number; user_id: number | null; username: string | null; action: string; entity_type: string | null;
  entity_id: string | null; details: Record<string, unknown>; ip_address: string | null; created_at: string;
}

export interface EsIndex {
  index: string; health: string; status: string; primary_shards: number | null; replicas: number | null;
  document_count: number | null; size_bytes: number | null; created_at: string | null; timestamp_field: string | null;
  field_count: number; detected_fields: Record<string, string | null>; latest_document_at: string | null; earliest_document_at: string | null;
}
