"""Explicit entity -> JSON serializers (never expose password hashes or secrets)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.models import (
    Alert,
    Application,
    AuditLog,
    Broker,
    BrokerSource,
    DiscoveryRecord,
    HeartbeatEvent,
    HeartbeatState,
    Host,
    MonitoringSchedule,
    ScanRun,
    SourceInvestigation,
    SourceMapping,
    User,
)


def _dt(v: datetime | None) -> str | None:
    return v.astimezone(timezone.utc).isoformat() if v else None


def broker_ref(b: Broker | None) -> dict | None:
    return {"id": b.id, "code": b.code, "name": b.name} if b else None


def broker_source(bs: BrokerSource) -> dict:
    return {
        "id": bs.id, "broker_id": bs.broker_id, "index_pattern": bs.index_pattern,
        "identity_field": bs.identity_field, "identity_value": bs.identity_value,
        "application_field": bs.application_field, "host_field": bs.host_field, "message_field": bs.message_field,
        "timestamp_field": bs.timestamp_field, "environment_field": bs.environment_field,
        "description": bs.description, "enabled": bs.enabled,
    }


def schedule(s: MonitoringSchedule | None) -> dict | None:
    if s is None:
        return None
    return {
        "id": s.id, "name": s.name, "description": s.description, "timezone": s.timezone,
        "days_of_week": s.days_of_week, "start_time": s.start_time.isoformat() if s.start_time else None,
        "end_time": s.end_time.isoformat() if s.end_time else None, "is_24x7": s.is_24x7, "enabled": s.enabled,
        "created_at": _dt(s.created_at), "updated_at": _dt(s.updated_at),
    }


def broker(b: Broker, extra: dict | None = None) -> dict:
    return {
        "id": b.id, "code": b.code, "name": b.name, "environment": b.environment, "description": b.description,
        "default_heartbeat_message": b.default_heartbeat_message, "poll_interval_seconds": b.poll_interval_seconds,
        "timeout_seconds": b.timeout_seconds, "timezone": b.timezone, "schedule_id": b.schedule_id,
        "schedule": schedule(b.schedule), "enabled": b.enabled,
        "sources": [broker_source(s) for s in b.sources], "created_by": b.created_by,
        "created_at": _dt(b.created_at), "updated_at": _dt(b.updated_at), **(extra or {}),
    }


def host_ref(h: Host | None) -> dict | None:
    return {"id": h.id, "hostname": h.display_name or h.hostname, "private_ip": h.private_ip} if h else None


def state(s: HeartbeatState | None) -> dict | None:
    if s is None:
        return None
    return {
        "status": s.status, "status_reason": s.status_reason, "last_heartbeat_at": _dt(s.last_heartbeat_at),
        "last_heartbeat_host": s.last_heartbeat_host, "last_poll_at": _dt(s.last_poll_at),
        "last_successful_poll_at": _dt(s.last_successful_poll_at),
        "last_status_change_at": _dt(s.last_status_change_at), "last_error": s.last_error,
        "last_error_at": _dt(s.last_error_at), "consecutive_errors": s.consecutive_errors,
        "in_schedule": s.in_schedule,
        "heartbeat_age_seconds": int((datetime.now(timezone.utc) - s.last_heartbeat_at).total_seconds())
        if s.last_heartbeat_at else None,
    }


def platform_default(key: str, fallback: int) -> int:
    """Platform default from Settings (cached ~5 s), used when broker/app leave a value empty."""
    from app.services.settings_service import cached_setting

    try:
        return int(cached_setting(key) or fallback)
    except Exception:  # noqa: BLE001
        return fallback


def application(a: Application) -> dict:
    b = a.broker
    return {
        "id": a.id, "broker_id": a.broker_id, "broker": broker_ref(b), "name": a.name, "description": a.description,
        "broker_source_id": a.broker_source_id, "host_id": a.host_id, "host": host_ref(a.host),
        "index_pattern": a.index_pattern, "application_field": a.application_field, "host_field": a.host_field,
        "message_field": a.message_field, "timestamp_field": a.timestamp_field,
        "expected_heartbeat_message": a.expected_heartbeat_message,
        "poll_interval_seconds": a.poll_interval_seconds, "timeout_seconds": a.timeout_seconds,
        "schedule_id": a.schedule_id, "schedule": schedule(a.schedule), "timezone": a.timezone,
        "enabled": a.enabled, "approval_status": a.approval_status, "discovered": a.discovered,
        "created_by": a.created_by, "created_at": _dt(a.created_at), "updated_at": _dt(a.updated_at),
        "effective": {
            "poll_interval_seconds": a.poll_interval_seconds or b.poll_interval_seconds
            or platform_default("heartbeat.default_poll_interval_seconds", 10),
            "timeout_seconds": a.timeout_seconds or b.timeout_seconds
            or platform_default("heartbeat.default_timeout_seconds", 30),
            "heartbeat_message": a.expected_heartbeat_message or b.default_heartbeat_message,
            "timezone": a.timezone or b.timezone,
            "index_pattern": a.index_pattern or (a.broker_source.index_pattern if a.broker_source else None) or (
                enabled[0].index_pattern if len(enabled := [s for s in b.sources if s.enabled]) == 1 else None),
        },
        "state": state(a.state),
    }


def host(h: Host, extra: dict | None = None) -> dict:
    return {
        "id": h.id, "hostname": h.display_name or h.hostname, "hostname_key": h.hostname,
        "private_ip": h.private_ip, "public_ip": h.public_ip, "ip_addresses": h.ip_addresses,
        "broker_id": h.broker_id, "broker": broker_ref(h.broker), "environment": h.environment,
        "os_name": h.os_name, "agent_name": h.agent_name, "agent_type": h.agent_type, "agent_id": h.agent_id,
        "agent_version": h.agent_version, "source_indices": h.source_indices,
        "first_seen_at": _dt(h.first_seen_at), "last_seen_at": _dt(h.last_seen_at),
        "discovery_status": h.discovery_status, "mapping_status": h.mapping_status, "notes": h.notes,
        "enriched_by": h.enriched_by, "enriched_at": _dt(h.enriched_at), "created_at": _dt(h.created_at),
        **(extra or {}),
    }


def source(s: SourceInvestigation, include_sample: bool = False) -> dict:
    out: dict[str, Any] = {
        "id": s.id, "index_name": s.index_name, "index_pattern": s.index_pattern,
        "application_name": s.application_name, "hostname": s.hostname, "host_ips": s.host_ips,
        "agent_name": s.agent_name, "agent_names": s.agent_names, "agent_type": s.agent_type,
        "agent_id": s.agent_id, "service_name": s.service_name, "log_path": s.log_path, "container": s.container,
        "broker_value": s.broker_value, "identity_values": s.identity_values, "environment": s.environment,
        "levels": s.levels, "first_seen_at": _dt(s.first_seen_at), "last_seen_at": _dt(s.last_seen_at),
        "document_count": s.document_count, "heartbeat_count": s.heartbeat_count, "other_count": s.other_count,
        "status": s.status, "status_reasons": s.status_reasons, "mapping_status": s.mapping_status,
        "broker_id": s.broker_id, "broker": broker_ref(s.broker), "suggested_broker_id": s.suggested_broker_id,
        "suggested_broker": broker_ref(s.suggested_broker), "host_id": s.host_id, "ignored": s.ignored,
        "ignored_reason": s.ignored_reason, "scan_window_start": _dt(s.scan_window_start),
        "scan_window_end": _dt(s.scan_window_end), "updated_at": _dt(s.updated_at),
        "latest_message": _latest_message(s),
    }
    if include_sample:
        out["sample_document"] = s.sample_document
        out["field_resolution"] = s.field_resolution
    return out


def _latest_message(s: SourceInvestigation) -> str | None:
    doc = (s.sample_document or {}).get("_source") if s.sample_document else None
    if not isinstance(doc, dict):
        return None
    from app.integrations.elasticsearch.fields import get_path

    fr = s.field_resolution or {}
    for role in ("message", "message_template"):
        info = fr.get(role)
        if isinstance(info, dict):
            v = get_path(doc, info["field"])
            if v:
                return str(v)[:500]
    return None


def source_mapping(m: SourceMapping) -> dict:
    return {
        "id": m.id, "source_investigation_id": m.source_investigation_id, "broker_id": m.broker_id,
        "broker": broker_ref(m.broker), "status": m.status, "notes": m.notes, "proposed_by": m.proposed_by,
        "proposed_at": _dt(m.proposed_at), "confirmed_by": m.confirmed_by, "confirmed_at": _dt(m.confirmed_at),
        "updated_by": m.updated_by, "updated_at": _dt(m.updated_at),
        "source": source(m.source) if m.source else None,
    }


def discovery(d: DiscoveryRecord, include_sample: bool = False) -> dict:
    out = {
        "id": d.id, "record_type": d.record_type, "status": d.status, "index_pattern": d.index_pattern,
        "index_name": d.index_name, "application_name": d.application_name, "hostname": d.hostname,
        "broker_value": d.broker_value, "environment": d.environment,
        "suggested_broker_id": d.suggested_broker_id, "suggested_broker": broker_ref(d.suggested_broker),
        "assigned_broker_id": d.assigned_broker_id, "assigned_broker": broker_ref(d.assigned_broker),
        "source_investigation_id": d.source_investigation_id, "application_id": d.application_id,
        "first_seen_at": _dt(d.first_seen_at), "last_seen_at": _dt(d.last_seen_at), "seen_count": d.seen_count,
        "identification_status": d.identification_status, "identification_reasons": d.identification_reasons,
        "reviewed_by": d.reviewed_by, "reviewed_at": _dt(d.reviewed_at), "rejection_reason": d.rejection_reason,
        "created_at": _dt(d.created_at),
    }
    if include_sample:
        out["sample_document"] = d.sample_document
    return out


def alert(a: Alert) -> dict:
    return {
        "id": a.id, "alert_type": a.alert_type, "severity": a.severity, "status": a.status,
        "broker_id": a.broker_id, "broker": broker_ref(a.broker), "application_id": a.application_id,
        "application": {"id": a.application.id, "name": a.application.name} if a.application else None,
        "source_host": a.source_host, "title": a.title, "description": a.description,
        "triggered_at": _dt(a.triggered_at), "last_updated_at": _dt(a.last_updated_at),
        "resolved_at": _dt(a.resolved_at), "acknowledged": a.acknowledged, "acknowledged_by": a.acknowledged_by,
        "acknowledged_at": _dt(a.acknowledged_at), "acknowledgement_note": a.acknowledgement_note,
        "related_alert_id": a.related_alert_id, "details": a.details,
        "duration_seconds": int(((a.resolved_at or datetime.now(timezone.utc)) - a.triggered_at).total_seconds()),
    }


def heartbeat_event(e: HeartbeatEvent) -> dict:
    return {
        "id": e.id, "application_id": e.application_id, "event_type": e.event_type, "event_ts": _dt(e.event_ts),
        "from_status": e.from_status, "to_status": e.to_status, "hostname": e.hostname, "details": e.details,
        "created_at": _dt(e.created_at),
    }


def user(u: User) -> dict:
    return {
        "id": u.id, "username": u.username, "email": u.email, "full_name": u.full_name, "role": u.role.name,
        "is_active": u.is_active, "last_login_at": _dt(u.last_login_at),
        "locked": bool(u.locked_until and u.locked_until > datetime.now(timezone.utc)),
        "must_change_password": u.must_change_password,
        "broker_access": [{"broker_id": a.broker_id, "can_approve": a.can_approve} for a in u.broker_access],
        "grants": list(u.grants or []),
        "created_at": _dt(u.created_at),
    }


def audit_log(a: AuditLog) -> dict:
    return {
        "id": a.id, "user_id": a.user_id, "username": a.username, "action": a.action,
        "entity_type": a.entity_type, "entity_id": a.entity_id, "details": a.details, "ip_address": a.ip_address,
        "created_at": _dt(a.created_at),
    }


def scan_run(r: ScanRun) -> dict:
    return {
        "id": r.id, "kind": r.kind, "status": r.status, "started_at": _dt(r.started_at),
        "finished_at": _dt(r.finished_at), "params": r.params, "summary": r.summary, "error": r.error,
        "triggered_by": r.triggered_by,
    }
