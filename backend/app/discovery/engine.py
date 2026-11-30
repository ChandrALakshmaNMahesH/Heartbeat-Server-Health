"""Automatic discovery of applications/sources and the approval workflow.

Discovery creates records. In manual mode only an administrator's approval puts an
application into monitoring. In automatic mode (default) brokers are created from the
broker field in the logs or, when the logs have none, from the index name prefix
(kedia-2026.11.13 -> KEDIA), and applications that log the heartbeat message are
approved automatically. Everything automatic is audited as "auto-discovery".
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import timedelta
from fnmatch import fnmatchcase

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.errors import BadRequest, Conflict
from app.database.base import utcnow
from app.integrations.elasticsearch.client import ESGateway
from app.models import (
    Application,
    Broker,
    BrokerSource,
    DiscoveryRecord,
    HeartbeatEvent,
    HeartbeatState,
    Host,
    HostSourceMapping,
    ScanRun,
    SourceInvestigation,
    SourceMapping,
    User,
)
from app.models.enums import (
    AppStatus,
    ApprovalStatus,
    DiscoveryStatus,
    DiscoveryType,
    HeartbeatEventType,
    MappingStatus,
    ScanKind,
    SourceStatus,
)
from app.services.audit import audit
from app.services.settings_service import get_setting
from app.source_investigation.service import recompute_identification, run_scan

logger = logging.getLogger(__name__)

AUTO_ACTOR = "auto-discovery"
_CODE_CLEAN = re.compile(r"[^A-Za-z0-9_\-]+")
_INDEX_PREFIX = re.compile(r"^([A-Za-z][A-Za-z0-9_]{1,31})-\*$")
NO_HEARTBEAT_REASON = ("No heartbeat messages seen, so this is not a heartbeat-monitored application. "
                       "It is reopened automatically if heartbeats appear.")


def record_key(row: SourceInvestigation) -> str:
    raw = "|".join([row.index_pattern, row.application_name or "", row.hostname or "", row.broker_value or ""])
    return hashlib.sha256(raw.encode()).hexdigest()[:64]


def _host_linked(db: Session, app: Application, hostname: str | None) -> bool:
    if not hostname:
        return True
    return (
        db.query(HostSourceMapping)
        .join(Host, Host.id == HostSourceMapping.host_id)
        .filter(HostSourceMapping.application_id == app.id, Host.hostname == hostname.lower())
        .first()
        is not None
    )


def classify(db: Session, row: SourceInvestigation) -> tuple[str | None, int | None]:
    """Return (record_type or None if already monitored, candidate broker id)."""
    broker_id = row.broker_id if row.mapping_status == MappingStatus.CONFIRMED else row.suggested_broker_id
    if row.status == SourceStatus.CONFLICTING:
        broker_id = None
    if broker_id is None:
        return DiscoveryType.UNKNOWN_BROKER, None
    app = (
        db.query(Application)
        .filter(Application.broker_id == broker_id, Application.name == row.application_name)
        .one_or_none()
    )
    if app is None:
        return DiscoveryType.NEW_APPLICATION, broker_id
    if not _host_linked(db, app, row.hostname):
        return DiscoveryType.NEW_SOURCE, broker_id
    return None, broker_id


def process_sources(db: Session, rows: list[SourceInvestigation], run: ScanRun | None) -> dict[str, int]:
    stats = {"new_records": 0, "updated_records": 0, "already_monitored": 0, "skipped_no_application": 0,
             "skipped_ignored": 0}
    now = utcnow()
    all_apps = not get_setting(db, "discovery.monitor_only_heartbeat_apps")
    # The same application usually appears in several daily indices (kedia-2026.11.12,
    # kedia-2026.11.13...) which all share one record key; records created in this run are
    # not flushed yet, so they are remembered here instead of inserted twice.
    created_now: dict[str, DiscoveryRecord] = {}
    for row in rows:
        if row.ignored:
            stats["skipped_ignored"] += 1
            continue
        if not row.application_name:
            stats["skipped_no_application"] += 1
            continue
        rtype, broker_id = classify(db, row)
        key = record_key(row)
        rec = created_now.get(key) or (
            db.query(DiscoveryRecord).filter(DiscoveryRecord.record_key == key).one_or_none())
        if rtype is None:
            stats["already_monitored"] += 1
            if rec is not None:
                rec.last_seen_at = row.last_seen_at or now
            continue
        if rec is None:
            rec = DiscoveryRecord(
                record_key=key,
                record_type=rtype,
                status=DiscoveryStatus.PENDING_APPROVAL,
                index_pattern=row.index_pattern,
                index_name=row.index_name,
                application_name=row.application_name,
                hostname=row.hostname,
                broker_value=row.broker_value,
                environment=row.environment,
                suggested_broker_id=broker_id,
                source_investigation_id=row.id,
                first_seen_at=row.first_seen_at or now,
                last_seen_at=row.last_seen_at or now,
                seen_count=1,
                sample_document=row.sample_document,
                identification_status=row.status,
                identification_reasons=row.status_reasons,
                scan_run_id=run.id if run else None,
            )
            db.add(rec)
            created_now[key] = rec
            stats["new_records"] += 1
        else:
            if (rec.status == DiscoveryStatus.REJECTED and rec.reviewed_by == AUTO_ACTOR
                    and ((row.heartbeat_count or 0) > 0 or all_apps)):
                rec.status = DiscoveryStatus.PENDING_APPROVAL  # heartbeats appeared: reconsider
                rec.rejection_reason = None
                rec.reviewed_by = None
                rec.reviewed_at = None
            rec.last_seen_at = max(filter(None, [rec.last_seen_at, row.last_seen_at])) if row.last_seen_at else now
            rec.seen_count += 1
            rec.index_name = row.index_name
            rec.source_investigation_id = row.id
            if rec.status == DiscoveryStatus.PENDING_APPROVAL:
                rec.record_type = rtype
                rec.suggested_broker_id = broker_id
                rec.sample_document = row.sample_document
                rec.identification_status = row.status
                rec.identification_reasons = row.status_reasons
            stats["updated_records"] += 1
    db.flush()
    return stats


def run_discovery(db: Session, es: ESGateway, triggered_by: str | None = None) -> ScanRun:
    patterns = list(get_setting(db, "discovery.index_patterns") or ["*"])
    lookback = int(get_setting(db, "discovery.lookback_minutes") or 60)
    end = utcnow()
    start = end - timedelta(minutes=lookback)
    # infrastructure indices (metricbeat...) are not scanned at all: large, and never applications
    exclude = list(get_setting(db, "discovery.ignore_index_patterns") or [])
    run, rows = run_scan(db, es, kind=ScanKind.DISCOVERY, patterns=patterns, start=start, end=end,
                         triggered_by=triggered_by or "discovery-worker", exclude=exclude)
    stats = process_sources(db, rows, run)
    if get_setting(db, "discovery.auto_approve"):
        created = auto_create_brokers(db, rows)
        if get_setting(db, "discovery.broker_from_index_name"):
            created += auto_create_index_brokers(db, rows)
        if created:
            recompute_identification(db, rows)
            stats = process_sources(db, rows, run)
        stats["auto_created_brokers"] = created
        stats["auto_approved"] = auto_approve_pending(db)
        if get_setting(db, "discovery.monitor_only_heartbeat_apps"):
            stats["set_aside_no_heartbeat"] = set_aside_non_heartbeat(db)
    run.summary = {**run.summary, "discovery": stats}
    db.flush()
    return run


# ----------------------------------------------------------- automatic mode
def _broker_field(row: SourceInvestigation) -> str | None:
    info = (row.field_resolution or {}).get("broker")
    return info.get("field") if isinstance(info, dict) else None


def auto_create_brokers(db: Session, rows: list[SourceInvestigation]) -> list[str]:
    """Create a broker for every broker identity value seen in the logs that no broker
    owns yet. Only possible when the documents carry a broker field; sources without
    one stay pending for a person to assign."""
    created: list[str] = []
    for row in rows:
        field = _broker_field(row)
        value = (row.broker_value or "").strip()
        if row.ignored or not value or not field or row.suggested_broker_id or row.broker_id:
            continue
        if row.status == SourceStatus.CONFLICTING:
            continue
        code = _CODE_CLEAN.sub("_", value).strip("_").upper()[:32]
        if len(code) < 2:
            continue
        broker = (
            db.query(Broker)
            .filter((func.lower(Broker.code) == code.lower()) | (func.lower(Broker.name) == value.lower()))
            .first()
        )
        if broker is None:
            broker = Broker(code=code, name=value[:128], created_by=AUTO_ACTOR,
                            description=f"Created automatically: '{field} = {value}' found in {row.index_pattern}")
            db.add(broker)
            db.flush()
            created.append(code)
            audit(db, None, "broker.auto_create", "broker", broker.id,
                  {"code": code, "identity_field": field, "identity_value": value, "index_pattern": row.index_pattern})
            logger.info("Auto-created broker %s from %s=%s in %s", code, field, value, row.index_pattern)
        exists = (
            db.query(BrokerSource)
            .filter(BrokerSource.broker_id == broker.id, BrokerSource.index_pattern == row.index_pattern,
                    BrokerSource.identity_field == field, BrokerSource.identity_value == value)
            .first()
        )
        if exists is None:
            db.add(BrokerSource(broker_id=broker.id, index_pattern=row.index_pattern, identity_field=field,
                                identity_value=value, description=f"Added automatically by {AUTO_ACTOR}"))
            db.flush()
    return created


def _index_broker_code(pattern: str, ignore: list[str]) -> str | None:
    """'kedia-*' -> 'KEDIA'. None for versioned/infrastructure patterns (metricbeat-7.14.0-*)."""
    if any(fnmatchcase(pattern, ig) for ig in ignore):
        return None
    m = _INDEX_PREFIX.match(pattern)
    return m.group(1).upper() if m else None


def auto_create_index_brokers(db: Session, rows: list[SourceInvestigation]) -> list[str]:
    """For logs WITHOUT a broker field: one broker per dedicated index prefix.

    Each broker gets a source rule for its own index pattern only, so an application's
    heartbeats are only ever read from that broker's indices (kedia-* never counts for
    UNIVEST, even when both run an application with the same name). The decision comes
    from the index name, never from an application name."""
    ignore = list(get_setting(db, "discovery.ignore_index_patterns") or [])
    only_hb = bool(get_setting(db, "discovery.monitor_only_heartbeat_apps"))
    # a broker is created only for index families where some application sends heartbeats,
    # so old or log-only indices do not produce empty brokers
    beating = {r.index_pattern for r in rows if (r.heartbeat_count or 0) > 0}
    created: list[str] = []
    for row in rows:
        if row.ignored or not row.application_name or (row.broker_value or "").strip():
            continue
        if only_hb and row.index_pattern not in beating:
            continue
        if row.suggested_broker_id or row.broker_id or row.status == SourceStatus.CONFLICTING:
            continue
        code = _index_broker_code(row.index_pattern, ignore)
        if code is None:
            continue
        broker = db.query(Broker).filter(func.lower(Broker.code) == code.lower()).first()
        if broker is None:
            broker = Broker(code=code, name=code, created_by=AUTO_ACTOR,
                            description=f"Created automatically from index pattern {row.index_pattern}")
            db.add(broker)
            db.flush()
            created.append(code)
            audit(db, None, "broker.auto_create", "broker", broker.id,
                  {"code": code, "index_pattern": row.index_pattern, "basis": "index name prefix"})
            logger.info("Auto-created broker %s from index pattern %s", code, row.index_pattern)
        exists = (db.query(BrokerSource)
                  .filter(BrokerSource.broker_id == broker.id, BrokerSource.index_pattern == row.index_pattern,
                          BrokerSource.identity_field.is_(None))
                  .first())
        if exists is None:
            db.add(BrokerSource(broker_id=broker.id, index_pattern=row.index_pattern,
                                description=f"Dedicated index pattern, added automatically by {AUTO_ACTOR}"))
            db.flush()
    return created


def _has_heartbeats(db: Session, rec: DiscoveryRecord) -> bool:
    src = db.get(SourceInvestigation, rec.source_investigation_id) if rec.source_investigation_id else None
    return bool(src and (src.heartbeat_count or 0) > 0)


def set_aside_non_heartbeat(db: Session) -> int:
    """Automatic mode: log sources that never log the heartbeat message (batch jobs, metric
    writers...) are set aside instead of waiting for approval forever."""
    n = 0
    pending = (db.query(DiscoveryRecord)
               .filter(DiscoveryRecord.status == DiscoveryStatus.PENDING_APPROVAL,
                       DiscoveryRecord.identification_status != SourceStatus.CONFLICTING)
               .all())
    for rec in pending:
        if not _has_heartbeats(db, rec):
            rec.status = DiscoveryStatus.REJECTED
            rec.rejection_reason = NO_HEARTBEAT_REASON
            rec.reviewed_by = AUTO_ACTOR
            rec.reviewed_at = utcnow()
            n += 1
    db.flush()
    return n


def auto_approve_pending(db: Session) -> list[str]:
    """Approve pending discoveries that have exactly one clear broker (PROBABLE) and,
    unless switched off, actually send heartbeats. Conflicting or broker-less records
    are left for a person."""
    approved: list[str] = []
    only_hb = bool(get_setting(db, "discovery.monitor_only_heartbeat_apps"))
    pending = (
        db.query(DiscoveryRecord)
        .filter(DiscoveryRecord.status == DiscoveryStatus.PENDING_APPROVAL,
                DiscoveryRecord.record_type.in_([DiscoveryType.NEW_APPLICATION, DiscoveryType.NEW_SOURCE]),
                DiscoveryRecord.suggested_broker_id.isnot(None),
                DiscoveryRecord.identification_status == SourceStatus.PROBABLE)
        .order_by(DiscoveryRecord.id)
        .all()
    )
    for rec in pending:
        if only_hb and not _has_heartbeats(db, rec):
            continue
        try:
            with db.begin_nested():
                app = approve(db, rec, None, rec.suggested_broker_id)
            approved.append(f"{app.broker.code}/{app.name}")
        except Exception:  # noqa: BLE001
            logger.exception("Auto-approval of discovery %s failed; left pending", rec.id)
    return approved


# ------------------------------------------------------------------ approval
def _effective(value, broker_value):
    return value if value is not None else broker_value


def ensure_state(db: Session, app: Application) -> HeartbeatState:
    state = db.get(HeartbeatState, app.id)
    if state is None:
        initial = (
            AppStatus.PENDING_APPROVAL if app.approval_status != ApprovalStatus.APPROVED
            else (AppStatus.UNKNOWN if app.enabled else AppStatus.DISABLED)
        )
        state = HeartbeatState(application_id=app.id, status=initial, last_status_change_at=utcnow(),
                               status_reason="Application created")
        db.add(state)
        db.add(HeartbeatEvent(application_id=app.id, event_type=HeartbeatEventType.STATUS_CHANGE,
                              event_ts=utcnow(), from_status=None, to_status=initial,
                              details={"reason": "Application created"}))
        db.flush()
    return state


def approve(
    db: Session,
    rec: DiscoveryRecord,
    user: User | None,
    broker_id: int | None,
    application_name: str | None = None,
    poll_interval_seconds: int | None = None,
    timeout_seconds: int | None = None,
    expected_heartbeat_message: str | None = None,
    ip: str | None = None,
) -> Application:
    if rec.status != DiscoveryStatus.PENDING_APPROVAL:
        raise Conflict(f"Discovery record is already {rec.status}")
    actor = user.username if user else AUTO_ACTOR
    broker_id = broker_id or rec.suggested_broker_id
    if broker_id is None:
        raise BadRequest("broker_id is required: this discovery has no resolved broker")
    broker = db.get(Broker, broker_id)
    if broker is None:
        raise BadRequest("Broker does not exist")
    name = (application_name or rec.application_name).strip()
    source = db.get(SourceInvestigation, rec.source_investigation_id) if rec.source_investigation_id else None

    app = db.query(Application).filter(Application.broker_id == broker.id, Application.name == name).one_or_none()
    created = False
    if app is None:
        fr = (source.field_resolution if source else {}) or {}
        app_field = (fr.get("application") or {}).get("field") if isinstance(fr.get("application"), dict) else None
        app = Application(
            broker_id=broker.id,
            name=name,
            index_pattern=rec.index_pattern,
            application_field=app_field,
            expected_heartbeat_message=expected_heartbeat_message,
            poll_interval_seconds=poll_interval_seconds,
            timeout_seconds=timeout_seconds,
            enabled=True,
            approval_status=ApprovalStatus.APPROVED,
            discovered=True,
            created_by=actor,
            description=f"Approved from discovery record #{rec.id}",
        )
        db.add(app)
        db.flush()
        ensure_state(db, app)
        created = True

    if rec.hostname:
        host = db.query(Host).filter(Host.hostname == rec.hostname.lower()).one_or_none()
        if host is not None:
            if host.broker_id is None:
                host.broker_id = broker.id
                host.mapping_status = MappingStatus.CONFIRMED
            elif host.broker_id != broker.id:
                host.mapping_status = MappingStatus.CONFLICTING
            link = (
                db.query(HostSourceMapping)
                .filter(HostSourceMapping.host_id == host.id,
                        HostSourceMapping.source_investigation_id == rec.source_investigation_id)
                .one_or_none()
            )
            if link is None:
                link = HostSourceMapping(host_id=host.id, source_investigation_id=rec.source_investigation_id,
                                         index_pattern=rec.index_pattern)
                db.add(link)
            link.application_id = app.id

    if source is not None:
        now = utcnow()
        db.query(SourceMapping).filter(
            SourceMapping.source_investigation_id == source.id, SourceMapping.status == MappingStatus.PENDING
        ).update({"status": MappingStatus.REJECTED, "updated_by": actor, "updated_at": now},
                 synchronize_session=False)
        db.add(SourceMapping(source_investigation_id=source.id, broker_id=broker.id, status=MappingStatus.CONFIRMED,
                             proposed_by=actor, proposed_at=now, confirmed_by=actor,
                             confirmed_at=now, notes=f"Confirmed via discovery approval #{rec.id}"))
        source.broker_id = broker.id
        source.mapping_status = MappingStatus.CONFIRMED
        db.flush()
        recompute_identification(db, [source])
        rec.identification_status = source.status
        rec.identification_reasons = source.status_reasons

    rec.status = DiscoveryStatus.APPROVED
    rec.assigned_broker_id = broker.id
    rec.application_id = app.id
    rec.reviewed_by = actor
    rec.reviewed_at = utcnow()
    audit(db, user, "discovery.approve", "discovery_record", rec.id,
          {"broker": broker.code, "application": name, "application_created": created, "hostname": rec.hostname}, ip)
    db.flush()
    return app


def reject(db: Session, rec: DiscoveryRecord, user: User, reason: str, ip: str | None = None) -> DiscoveryRecord:
    if rec.status != DiscoveryStatus.PENDING_APPROVAL:
        raise Conflict(f"Discovery record is already {rec.status}")
    if not reason or not reason.strip():
        raise BadRequest("A rejection reason is required")
    rec.status = DiscoveryStatus.REJECTED
    rec.rejection_reason = reason.strip()
    rec.reviewed_by = user.username
    rec.reviewed_at = utcnow()
    audit(db, user, "discovery.reject", "discovery_record", rec.id,
          {"application": rec.application_name, "reason": reason.strip()}, ip)
    db.flush()
    return rec
