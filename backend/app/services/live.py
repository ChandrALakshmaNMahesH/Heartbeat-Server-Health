"""Live dashboard snapshot, pushed to browsers over Server-Sent Events.

One snapshot holds everything the monitoring screens need (brokers, applications with
status and timings, Elasticsearch connection state, platform defaults). It is built from
the platform's own database only; Elasticsearch is never queried here and no connection
details are included.

Snapshots are cached briefly per broker-visibility scope so many open browsers cost
one database read per scope per check interval, not one each.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.models import Alert, Application, Broker, DiscoveryRecord, HeartbeatState, WorkerStatus
from app.models.enums import AlertStatus, AppStatus, ApprovalStatus
from app.services.settings_service import get_setting

STATUS_MAP = {AppStatus.HEALTHY: "UP", AppStatus.UNHEALTHY: "DOWN", AppStatus.DISABLED: "DISABLED"}


def _iso(v: datetime | None) -> str | None:
    return v.astimezone(timezone.utc).isoformat() if v else None


def platform_defaults(db: Session) -> dict:
    return {
        "expected_interval_seconds": int(get_setting(db, "heartbeat.expected_interval_seconds") or 30),
        "timeout_seconds": int(get_setting(db, "heartbeat.default_timeout_seconds") or 30),
        "poll_interval_seconds": int(get_setting(db, "heartbeat.default_poll_interval_seconds") or 10),
        "display_timezone": str(get_setting(db, "heartbeat.default_timezone") or get_settings().app_timezone),
    }


def build_snapshot(db: Session, broker_ids: set[int] | None) -> dict:
    """broker_ids=None means all brokers (Super Admin)."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    defaults = platform_defaults(db)

    bq = db.query(Broker)
    aq = db.query(Application, HeartbeatState).outerjoin(
        HeartbeatState, HeartbeatState.application_id == Application.id
    ).filter(Application.approval_status == ApprovalStatus.APPROVED)
    if broker_ids is not None:
        ids = list(broker_ids) or [-1]
        bq = bq.filter(Broker.id.in_(ids))
        aq = aq.filter(Application.broker_id.in_(ids))
    brokers = bq.order_by(Broker.name).all()

    hb_worker = db.get(WorkerStatus, "heartbeat")
    worker_ok = bool(hb_worker and hb_worker.last_heartbeat_at and
                     (now - hb_worker.last_heartbeat_at).total_seconds() <= s.worker_stale_after_seconds)
    details = (hb_worker.details or {}) if hb_worker else {}
    es_alert = (db.query(Alert).filter(Alert.dedup_key == "system:elasticsearch", Alert.status == AlertStatus.OPEN)
                .one_or_none())
    if es_alert is not None or details.get("es_available") is False:
        es_status = "DOWN"
    elif details.get("es_available"):
        es_status = "UP"
    else:
        es_status = "UNKNOWN"

    by_broker = {b.id: b for b in brokers}
    apps_out = []
    for app, st in aq.order_by(Application.name).all():
        b = by_broker.get(app.broker_id)
        if b is None:
            continue
        raw = AppStatus(st.status) if st else AppStatus.UNKNOWN
        status = STATUS_MAP.get(raw, "UNKNOWN")
        if not app.enabled or not b.enabled:
            status, monitoring = "DISABLED", "Disabled"
        elif not worker_ok:
            monitoring = "Paused — monitoring worker not running"
        elif es_status == "DOWN":
            monitoring = "Paused — Elasticsearch unavailable"
        elif st is not None and st.last_error:
            monitoring = "Check failing"
        elif st is not None and not st.in_schedule:
            monitoring = "Outside monitoring hours"
        else:
            monitoring = "Active"
        apps_out.append({
            "id": app.id,
            "name": app.name,
            "broker_id": app.broker_id,
            "status": status,
            "last_heartbeat_at": _iso(st.last_heartbeat_at) if st else None,
            "last_status_change_at": _iso(st.last_status_change_at) if st else None,
            "host": (st.last_heartbeat_host if st else None) or (app.host.hostname if app.host else None),
            "expected_interval_seconds": defaults["expected_interval_seconds"],
            "timeout_seconds": int(app.timeout_seconds or b.timeout_seconds or defaults["timeout_seconds"]),
            "poll_interval_seconds": int(app.poll_interval_seconds or b.poll_interval_seconds
                                         or defaults["poll_interval_seconds"]),
            "monitoring": monitoring,
            "reason": st.status_reason if st else None,
            "error": (st.last_error[:300] if st and st.last_error else None),
        })

    brokers_out = []
    links = dict(get_setting(db, "metrics.server_brokers") or {})
    for b in brokers:
        mine = [a for a in apps_out if a["broker_id"] == b.id]
        last = max((a["last_heartbeat_at"] for a in mine if a["last_heartbeat_at"]), default=None)
        counts = {k: sum(1 for a in mine if a["status"] == k) for k in ("UP", "DOWN", "UNKNOWN", "DISABLED")}
        brokers_out.append({"id": b.id, "code": b.code, "name": b.name, "enabled": b.enabled,
                            "total": len(mine), **{k.lower(): v for k, v in counts.items()},
                            "last_activity_at": last,
                            "servers": sum(1 for c in links.values() if c.lower() == b.code.lower())})

    pend = db.query(DiscoveryRecord).filter(DiscoveryRecord.status == "PENDING_APPROVAL",
                                            DiscoveryRecord.record_type == "UNKNOWN_BROKER")
    if broker_ids is not None:
        pending_unresolved = 0  # unassigned sources are visible to Super Admins only
    else:
        pending_unresolved = pend.count()

    return {
        "elasticsearch": es_status,
        "elasticsearch_down_since": _iso(es_alert.triggered_at) if es_alert else None,
        "worker": "RUNNING" if worker_ok else ("STALE" if hb_worker else "NOT_STARTED"),
        "last_cycle_at": details.get("last_cycle_at"),
        "defaults": defaults,
        "brokers": brokers_out,
        "applications": apps_out,
        "pending_unresolved": pending_unresolved,
    }


class SnapshotCache:
    """Shares one snapshot per broker-visibility scope for ``ttl`` seconds."""

    def __init__(self, ttl: float):
        self.ttl = ttl
        self._lock = threading.Lock()
        self._items: dict[tuple, tuple[float, dict]] = {}

    def get(self, sf: sessionmaker, broker_ids: set[int] | None) -> dict:
        key = ("all",) if broker_ids is None else tuple(sorted(broker_ids))
        with self._lock:
            hit = self._items.get(key)
            if hit and time.monotonic() - hit[0] < self.ttl:
                return hit[1]
        with sf() as db:
            snap = build_snapshot(db, broker_ids)
        with self._lock:
            self._items[key] = (time.monotonic(), snap)
            if len(self._items) > 256:
                oldest = min(self._items, key=lambda k: self._items[k][0])
                self._items.pop(oldest, None)
        return snap
