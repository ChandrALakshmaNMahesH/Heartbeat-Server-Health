"""Investigation orchestration: scan ES, persist sources/hosts, recompute identification."""
from __future__ import annotations

import hashlib
import ipaddress
import logging
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.locks import FileLock
from app.database.base import utcnow
from app.integrations.elasticsearch.client import ESGateway
from app.models import Broker, BrokerSource, Host, HostSourceMapping, ScanRun, SourceInvestigation, SourceMapping
from app.models.enums import MappingStatus, ScanStatus, SourceStatus
from app.services.settings_service import get_setting
from app.source_investigation.analyzer import SourceAnalyzer, SourceObservation
from app.source_investigation.identification import (
    BrokerSourceRule,
    SourceFacts,
    evaluate,
    match_brokers,
)

logger = logging.getLogger(__name__)



class ScanAlreadyRunning(Exception):
    pass


def try_scan_lock(db: Session) -> bool:
    """Investigation and discovery scans never overlap (API and worker processes share one
    lock file). The lock is held until the caller's transaction commits or rolls back."""
    lock = FileLock("scan")
    if not lock.try_acquire():
        return False
    db.connection()  # make sure a session transaction exists, so its end releases the lock

    def _release(_session, transaction) -> None:
        if transaction.parent is None:  # outermost transaction ended (commit, rollback or close)
            lock.release()  # idempotent; the listener dies with the short-lived session

    event.listen(db, "after_transaction_end", _release)
    db.info["scan_lock_release"] = lock.release
    return True


def source_key(o: SourceObservation) -> str:
    raw = "|".join(
        [o.index_name, o.application_name or "", o.hostname or "", o.broker_value or "", o.environment or ""]
        + [f"{k}={v}" for k, v in sorted(o.identity_values.items())]
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:64]


def load_rules(db: Session) -> list[BrokerSourceRule]:
    rows = (
        db.query(BrokerSource, Broker)
        .join(Broker, Broker.id == BrokerSource.broker_id)
        .filter(BrokerSource.enabled.is_(True))
        .all()
    )
    return [
        BrokerSourceRule(b.id, b.name, bs.index_pattern, bs.identity_field, bs.identity_value) for bs, b in rows
    ]


def source_overrides(db: Session) -> list[tuple[str, dict[str, str]]]:
    out = []
    for bs in db.query(BrokerSource).filter(BrokerSource.enabled.is_(True)).all():
        out.append(
            (
                bs.index_pattern,
                {
                    "application": bs.application_field or "",
                    "hostname": bs.host_field or "",
                    "message": bs.message_field or "",
                    "timestamp": bs.timestamp_field or "",
                    "environment": bs.environment_field or "",
                },
            )
        )
    return out


def build_analyzer(db: Session, es: ESGateway) -> SourceAnalyzer:
    s = get_settings()
    messages = {get_setting(db, "heartbeat.default_message") or "HeartBeat : OK"}
    messages.update(m for (m,) in db.query(Broker.default_heartbeat_message).all() if m)
    return SourceAnalyzer(
        es,
        heartbeat_messages=sorted(messages),
        default_timestamp_field=s.es_default_timestamp_field,
        global_overrides=s.field_overrides,
        max_buckets=s.es_max_composite_buckets,
        exclude_hidden=s.es_exclude_hidden,
        sample_max_chars=s.es_sample_source_max_chars,
    )


def _primary_private_ip(ips: list[str]) -> str | None:
    v4 = []
    for ip in ips:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if addr.version == 4 and not addr.is_loopback:
            v4.append(addr)
    private = [a for a in v4 if a.is_private]
    pick = private or v4
    return str(sorted(pick)[0]) if pick else None


def _public_ip(ips: list[str]) -> str | None:
    for ip in ips:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if addr.version == 4 and addr.is_global:
            return str(addr)
    return None


def upsert_host(db: Session, o: SourceObservation) -> Host | None:
    if not o.hostname:
        return None
    key = o.hostname.lower()
    host = db.query(Host).filter(Host.hostname == key).one_or_none()
    if host is None:
        host = Host(hostname=key, display_name=o.hostname, discovery_status="DISCOVERED", mapping_status=MappingStatus.UNMAPPED,
                    ip_addresses=[], source_indices=[])
        db.add(host)
    ips = sorted(set((host.ip_addresses or []) + o.host_ips))
    host.ip_addresses = ips
    if not host.enriched_by:  # never overwrite administrator enrichment
        host.private_ip = _primary_private_ip(ips) or host.private_ip
        host.public_ip = _public_ip(ips) or host.public_ip
        host.environment = o.environment or host.environment
        host.os_name = o.os_name or host.os_name
    host.agent_name = o.agent_name or host.agent_name
    host.agent_type = o.agent_type or host.agent_type
    host.agent_id = o.agent_id or host.agent_id
    host.agent_version = o.agent_version or host.agent_version
    host.source_indices = sorted(set((host.source_indices or []) + [o.index_pattern]))
    if o.first_seen and (host.first_seen_at is None or o.first_seen < host.first_seen_at):
        host.first_seen_at = o.first_seen
    if o.last_seen and (host.last_seen_at is None or o.last_seen > host.last_seen_at):
        host.last_seen_at = o.last_seen
    db.flush()
    return host


def upsert_source(db: Session, o: SourceObservation, run: ScanRun, start: datetime, end: datetime) -> SourceInvestigation:
    key = source_key(o)
    row = db.query(SourceInvestigation).filter(SourceInvestigation.source_key == key).one_or_none()
    if row is None:
        row = SourceInvestigation(
            source_key=key,
            index_name=o.index_name,
            index_pattern=o.index_pattern,
            application_name=o.application_name,
            hostname=o.hostname,
            broker_value=o.broker_value,
            environment=o.environment,
            identity_values=o.identity_values,
            first_seen_at=o.first_seen,
            status=SourceStatus.UNRESOLVED,
            mapping_status=MappingStatus.UNMAPPED,
            status_reasons=[],
        )
        db.add(row)
    elif o.first_seen and (row.first_seen_at is None or o.first_seen < row.first_seen_at):
        row.first_seen_at = o.first_seen
    if o.last_seen and (row.last_seen_at is None or o.last_seen >= row.last_seen_at):
        row.last_seen_at = o.last_seen
        row.sample_document = o.sample
    elif row.sample_document is None:
        row.sample_document = o.sample
    row.host_ips = o.host_ips
    row.agent_name = o.agent_name
    row.agent_names = o.agent_names
    row.agent_type = o.agent_type
    row.agent_id = o.agent_id
    row.service_name = o.service_name
    row.log_path = o.log_path
    row.container = o.container
    row.levels = o.levels
    row.document_count = o.doc_count
    row.heartbeat_count = o.heartbeat_count
    row.other_count = (o.doc_count - o.heartbeat_count) if o.heartbeat_count is not None else None
    row.field_resolution = o.field_resolution
    row.scan_window_start = start
    row.scan_window_end = end
    row.scan_run_id = run.id
    db.flush()
    host = upsert_host(db, o)
    if host is not None:
        row.host_id = host.id
        exists = (
            db.query(HostSourceMapping)
            .filter(HostSourceMapping.host_id == host.id, HostSourceMapping.source_investigation_id == row.id)
            .one_or_none()
        )
        if exists is None:
            db.add(HostSourceMapping(host_id=host.id, source_investigation_id=row.id, index_pattern=o.index_pattern))
    return row


def recompute_identification(db: Session, rows: list[SourceInvestigation] | None = None) -> dict[str, int]:
    """Re-evaluate identification status. With rows=None, all sources are recomputed."""
    rules = load_rules(db)
    all_rows = db.query(SourceInvestigation).all() if rows is None else rows
    patterns = {r.index_pattern for r in all_rows}
    # sibling broker values: same pattern+application+host, any broker value
    siblings: dict[tuple, set[str]] = defaultdict(set)
    if patterns:
        for p, a, h, bv in (
            db.query(
                SourceInvestigation.index_pattern,
                SourceInvestigation.application_name,
                SourceInvestigation.hostname,
                SourceInvestigation.broker_value,
            )
            .filter(SourceInvestigation.index_pattern.in_(patterns), SourceInvestigation.ignored.is_(False))
            .all()
        ):
            if bv is not None:
                siblings[(p, a, h)].add(bv)
    confirmed = {
        m.source_investigation_id: m
        for m in db.query(SourceMapping).filter(SourceMapping.status == MappingStatus.CONFIRMED).all()
    }
    counts: dict[str, int] = defaultdict(int)
    for row in all_rows:
        broker_field = (row.field_resolution or {}).get("broker") or {}
        facts = SourceFacts(
            index_name=row.index_name,
            index_pattern=row.index_pattern,
            application_name=row.application_name,
            hostname=row.hostname,
            broker_value=row.broker_value,
            broker_field=broker_field.get("field") if isinstance(broker_field, dict) else None,
            identity_values=row.identity_values or {},
        )
        matches = match_brokers(facts, rules)
        cm = confirmed.get(row.id)
        status, reasons, suggested = evaluate(
            facts,
            matches,
            ignored=row.ignored,
            ignored_reason=row.ignored_reason,
            confirmed_broker_id=cm.broker_id if cm else None,
            confirmed_broker_name=cm.broker.name if cm else None,
            confirmed_by=cm.confirmed_by if cm else None,
            sibling_broker_values=siblings.get((row.index_pattern, row.application_name, row.hostname), set()),
        )
        row.status = status
        row.status_reasons = reasons
        row.suggested_broker_id = suggested
        if cm:
            row.broker_id = cm.broker_id
            row.mapping_status = MappingStatus.CONFLICTING if status == SourceStatus.CONFLICTING else MappingStatus.CONFIRMED
        counts[status] += 1
    db.flush()
    return dict(counts)


def run_scan(
    db: Session,
    es: ESGateway,
    *,
    kind: str,
    patterns: list[str],
    start: datetime,
    end: datetime,
    triggered_by: str | None,
    exclude: list[str] | None = None,
) -> tuple[ScanRun, list[SourceInvestigation]]:
    """Run a scan inside the caller's transaction. Caller commits.

    All Elasticsearch queries run first; the database is written only afterwards, so the
    SQLite write lock is never held while waiting for Elasticsearch."""
    if not try_scan_lock(db):
        raise ScanAlreadyRunning("Another investigation/discovery scan is running; try again shortly")
    try:
        return _run_scan(db, es, kind=kind, patterns=patterns, start=start, end=end, triggered_by=triggered_by,
                         exclude=exclude)
    except BaseException:
        release = db.info.pop("scan_lock_release", None)
        if release:
            release()
        raise


def _run_scan(db, es, *, kind, patterns, start, end, triggered_by, exclude=None):
    started_at = utcnow()
    analyzer = build_analyzer(db, es)
    analyzer.exclude_globs = list(exclude or [])
    identity_fields = {r.identity_field for r in load_rules(db) if r.identity_field}
    overrides = source_overrides(db)
    touched: list[SourceInvestigation] = []
    warnings: list[str] = []
    indices_matched: set[str] = set()
    indices_scanned: set[str] = set()
    truncated = False
    observations = []
    for pattern in patterns:
        res = analyzer.scan(pattern, start, end, identity_fields=identity_fields, source_overrides=overrides)
        warnings.extend(res.warnings)
        indices_matched.update(res.indices_matched)
        indices_scanned.update(res.indices_scanned)
        truncated = truncated or res.truncated
        observations.extend(res.observations)
    run = ScanRun(
        kind=kind, status=ScanStatus.RUNNING, started_at=started_at,
        params={"patterns": patterns, "start": start.isoformat(), "end": end.isoformat()},
        triggered_by=triggered_by,
    )
    db.add(run)
    db.flush()
    for o in observations:
        touched.append(upsert_source(db, o, run, start, end))
    counts = recompute_identification(db, touched)
    run.status = ScanStatus.PARTIAL if (truncated or warnings) else ScanStatus.SUCCESS
    run.finished_at = utcnow()
    run.summary = {
        "indices_matched": len(indices_matched),
        "indices_scanned": len(indices_scanned),
        "sources_observed": len(touched),
        "status_counts": counts,
        "truncated": truncated,
        "warnings": warnings[:100],
    }
    db.flush()
    return run, touched


def default_window(db: Session, lookback_hours: int | None) -> tuple[datetime, datetime]:
    default = int(get_setting(db, "investigation.default_lookback_hours") or 24)
    maximum = int(get_setting(db, "investigation.max_lookback_hours") or 720)
    hours = max(1, min(int(lookback_hours or default), maximum))
    end = utcnow()
    return end - timedelta(hours=hours), end
