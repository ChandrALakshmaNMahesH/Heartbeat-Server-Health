export type LiveStatus = "UP" | "DOWN" | "UNKNOWN" | "DISABLED";

export interface LiveApp {
  id: number;
  name: string;
  broker_id: number;
  status: LiveStatus;
  last_heartbeat_at: string | null;
  last_status_change_at: string | null;
  host: string | null;
  expected_interval_seconds: number;
  timeout_seconds: number;
  poll_interval_seconds: number;
  monitoring: string;
  reason: string | null;
  error: string | null;
}

export interface LiveBroker {
  id: number;
  code: string;
  name: string;
  enabled: boolean;
  total: number;
  up: number;
  down: number;
  unknown: number;
  disabled: number;
  last_activity_at: string | null;
  servers?: number;
}

export interface LiveSnapshot {
  elasticsearch: "UP" | "DOWN" | "UNKNOWN";
  elasticsearch_down_since: string | null;
  worker: "RUNNING" | "STALE" | "NOT_STARTED";
  last_cycle_at: string | null;
  defaults: { expected_interval_seconds: number; timeout_seconds: number; poll_interval_seconds: number; display_timezone: string };
  brokers: LiveBroker[];
  applications: LiveApp[];
  pending_unresolved: number;
  sent_at: string;
}

export type Connection = "connecting" | "live" | "reconnecting";
