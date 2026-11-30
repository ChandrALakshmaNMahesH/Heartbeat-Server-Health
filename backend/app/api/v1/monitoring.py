from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, PageParams, get_db, page_params, paginate, require_perm
from app.api.v1.applications import get_app
from app.api.v1.health import worker_rows
from app.core.config import get_settings
from app.core.errors import BadRequest, NotFound
from app.core.permissions import P_READ
from app.database.base import utcnow
from app.database.session import db_ping
from app.models import (
    Alert,
    Application,
    Broker,
    DiscoveryRecord,
    HeartbeatEvent,
    HeartbeatState,
    Host,
    ScanRun,
    SourceInvestigation,
)
from app.models.enums import AlertStatus, AlertType, AppStatus, HeartbeatEventType, ScanKind
from app.monitoring.availability import compute_availability, daily_trend
from app.schemas import serializers as ser
from app.services.settings_service import get_setting

router = APIRouter(prefix="/monitoring", tags=["Monitoring"])

def _default_poll(db: Session) -> int:
    return int(get_setting(db, "heartbeat.default_poll_interval_seconds") or 10)


RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}


def resolve_range(range_: str, start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    now = utcnow()
    if range_ == "custom":
        if start is None or end is None:
            raise BadRequest("custom range requires start and end")
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        if start >= end:
            raise BadRequest("start must be before end")
        if end - start > timedelta(days=93):
            raise BadRequest("custom range may not exceed 93 days")
        return start, end
    return now - RANGES[range_], now


@router.get("/overview")
def overview(scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    s = get_settings()
    brokers = scope.filter_brokers(db.query(Broker), Broker.id).all()
    broker_ids = [b.id for b in brokers]
    app_q = scope.filter_brokers(db.query(Application), Application.broker_id)
    apps = app_q.all()
    states = {st.application_id: st for st in db.query(HeartbeatState).filter(
        HeartbeatState.application_id.in_([a.id for a in apps] or [-1])).all()}
    app_counts = {k: 0 for k in AppStatus}
    per_broker: dict[int, dict] = {b.id: {"broker": ser.broker_ref(b), "enabled": b.enabled,
                                          **{k.value: 0 for k in AppStatus}} for b in brokers}
    for a in apps:
        st = states.get(a.id)
        status = AppStatus(st.status) if st else AppStatus.UNKNOWN
        app_counts[status] += 1
        per_broker[a.broker_id][status.value] += 1
    broker_health = {"HEALTHY": 0, "UNHEALTHY": 0, "PENDING": 0, "DISABLED": 0}
    for b in brokers:
        row = per_broker[b.id]
        if not b.enabled:
            row["health"] = "DISABLED"
        elif row["UNHEALTHY"]:
            row["health"] = "UNHEALTHY"
        elif row["HEALTHY"]:
            row["health"] = "HEALTHY"
        else:
            row["health"] = "PENDING"
        broker_health[row["health"]] += 1

    disc_q = db.query(DiscoveryRecord).filter(DiscoveryRecord.status == "PENDING_APPROVAL")
    if not scope.is_super:
        disc_q = disc_q.filter(DiscoveryRecord.suggested_broker_id.in_(broker_ids or [-1]))
    pending_approvals = disc_q.count()

    src_q = db.query(SourceInvestigation)
    if not scope.is_super:
        src_q = src_q.filter((SourceInvestigation.broker_id.in_(broker_ids or [-1])) |
                             (SourceInvestigation.suggested_broker_id.in_(broker_ids or [-1])))
    src_counts = dict(src_q.with_entities(SourceInvestigation.status, func.count()).group_by(SourceInvestigation.status).all())
    indices = src_q.with_entities(func.count(func.distinct(SourceInvestigation.index_name))).scalar()
    host_q = db.query(Host)
    if not scope.is_super:
        host_q = host_q.filter(Host.broker_id.in_(broker_ids or [-1]))
    active_hosts = host_q.filter(Host.last_seen_at >= utcnow() - timedelta(hours=24)).count()
    unresolved = (
        src_q.filter(SourceInvestigation.status.in_(["UNRESOLVED", "CONFLICTING"]))
        .order_by(SourceInvestigation.last_seen_at.desc().nullslast()).limit(10).all()
    )

    alert_q = scope.filter_brokers(db.query(Alert), Alert.broker_id) if not scope.is_super else db.query(Alert)
    active_alerts = alert_q.filter(Alert.status == AlertStatus.OPEN).count()
    since = utcnow() - timedelta(hours=24)
    recovered_24h = alert_q.filter(Alert.alert_type == AlertType.HEARTBEAT_RECOVERY, Alert.triggered_at >= since).count()
    recent_incidents = (
        alert_q.filter(Alert.alert_type.in_([AlertType.HEARTBEAT_TIMEOUT, AlertType.HEARTBEAT_RECOVERY]))
        .order_by(Alert.last_updated_at.desc()).limit(10).all()
    )
    last_disc = db.query(ScanRun).filter(ScanRun.kind == ScanKind.DISCOVERY).order_by(ScanRun.started_at.desc()).first()
    run_day = func.date(ScanRun.started_at)  # UTC day
    discovery_activity = (
        db.query(run_day, func.count()).filter(ScanRun.started_at >= utcnow() - timedelta(days=7))
        .group_by(run_day).all()
    )
    rec_day = func.date(DiscoveryRecord.created_at)
    new_disc = (
        db.query(rec_day, func.count()).filter(DiscoveryRecord.created_at >= utcnow() - timedelta(days=7))
        .group_by(rec_day).all()
    )
    workers = worker_rows(db)
    db_ok, _ = db_ping()
    es_alert = db.query(Alert).filter(Alert.dedup_key == "system:elasticsearch", Alert.status == AlertStatus.OPEN).first()
    hb_details = workers["heartbeat"].get("details") or {}
    monitored_ids = [a.id for a in apps if a.enabled and a.approval_status == "APPROVED"]
    return {
        "generated_at": utcnow().isoformat(),
        "brokers": {"total": len(brokers), "healthy": broker_health["HEALTHY"], "unhealthy": broker_health["UNHEALTHY"],
                    "pending": broker_health["PENDING"], "disabled": broker_health["DISABLED"]},
        "applications": {"total": len(apps), "healthy": app_counts[AppStatus.HEALTHY],
                         "unhealthy": app_counts[AppStatus.UNHEALTHY], "unknown": app_counts[AppStatus.UNKNOWN],
                         "disabled": app_counts[AppStatus.DISABLED],
                         "pending_approval": app_counts[AppStatus.PENDING_APPROVAL] + pending_approvals,
                         "pending_discoveries": pending_approvals},
        "sources": {"indices": indices, "total": sum(src_counts.values()), "confirmed": src_counts.get("CONFIRMED", 0),
                    "probable": src_counts.get("PROBABLE", 0), "unresolved": src_counts.get("UNRESOLVED", 0),
                    "conflicting": src_counts.get("CONFLICTING", 0), "ignored": src_counts.get("IGNORED", 0),
                    "active_hosts_24h": active_hosts,
                    "last_discovery_at": last_disc.started_at.isoformat() if last_disc else None,
                    "last_discovery_status": last_disc.status if last_disc else None},
        "operations": {
            "active_alerts": active_alerts,
            "recovered_24h": recovered_24h,
            "elasticsearch": "DOWN" if (es_alert or hb_details.get("es_available") is False) else (
                "UP" if hb_details.get("es_available") else "UNKNOWN"),
            "database": "UP" if db_ok else "DOWN",
            "heartbeat_engine": workers["heartbeat"]["status"],
            "discovery_engine": workers["discovery"]["status"],
            "last_successful_poll_at": (lambda v: v.isoformat() if v else None)(
                db.query(func.max(HeartbeatState.last_successful_poll_at)).scalar()),
        },
        "broker_health": list(per_broker.values()),
        "recent_incidents": [ser.alert(a) for a in recent_incidents],
        "unresolved_sources": [ser.source(r) for r in unresolved],
        "availability_trend": daily_trend(db, monitored_ids, 7, s.app_timezone),
        "discovery_activity": {
            "runs": [{"day": str(d)[:10], "count": n} for d, n in sorted(discovery_activity)],
            "new_records": [{"day": str(d)[:10], "count": n} for d, n in sorted(new_disc)],
        },
    }


@router.get("/applications")
def application_states(p: PageParams = Depends(page_params), broker_id: int | None = None,
                       status: str | None = Query(None, pattern="^(HEALTHY|UNHEALTHY|UNKNOWN|DISABLED|PENDING_APPROVAL)$"),
                       scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    q = db.query(Application).outerjoin(HeartbeatState, HeartbeatState.application_id == Application.id)
    q = scope.filter_brokers(q, Application.broker_id)
    if broker_id:
        q = q.filter(Application.broker_id == broker_id)
    if status:
        q = q.filter(HeartbeatState.status == status)
    if p.q:
        q = q.filter(Application.name.ilike(f"%{p.q}%"))
    return paginate(q, p, {"name": Application.name, "status": HeartbeatState.status,
                           "last_heartbeat_at": HeartbeatState.last_heartbeat_at,
                           "last_status_change_at": HeartbeatState.last_status_change_at},
                    HeartbeatState.last_status_change_at, ser.application)


@router.get("/brokers/{broker_id}")
def broker_monitoring(broker_id: int, range: str = Query("24h", pattern="^(24h|7d|30d|custom)$"),
                      start: datetime | None = None, end: datetime | None = None,
                      scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    b = db.get(Broker, broker_id)
    if b is None:
        raise NotFound("Broker")
    scope.require_broker(b.id, "Broker")
    rs, re_ = resolve_range(range, start, end)
    apps = db.query(Application).filter(Application.broker_id == b.id).order_by(Application.name).all()
    rows = []
    for a in apps:
        av = compute_availability(db, a.id, rs, re_, a.poll_interval_seconds or b.poll_interval_seconds or _default_poll(db))
        rows.append({**ser.application(a), "availability": {k: v for k, v in av.items()
                                                             if k not in ("segments", "incidents")}})
    open_alerts = db.query(Alert).filter(Alert.broker_id == b.id, Alert.status == AlertStatus.OPEN).all()
    return {"broker": ser.broker(b), "range": {"start": rs.isoformat(), "end": re_.isoformat()},
            "applications": rows, "open_alerts": [ser.alert(x) for x in open_alerts]}


@router.get("/applications/{app_id}")
def application_monitoring(app_id: int, scope: AccessScope = Depends(require_perm(P_READ)),
                           db: Session = Depends(get_db)):
    app = get_app(db, scope, app_id)
    now = utcnow()
    av = compute_availability(db, app.id, now - timedelta(hours=24), now,
                              app.poll_interval_seconds or app.broker.poll_interval_seconds or _default_poll(db))
    recent = (
        db.query(HeartbeatEvent).filter(HeartbeatEvent.application_id == app.id)
        .order_by(HeartbeatEvent.event_ts.desc(), HeartbeatEvent.id.desc()).limit(20).all()
    )
    open_alert = db.query(Alert).filter(Alert.dedup_key == f"hb_timeout:{app.id}", Alert.status == AlertStatus.OPEN).first()
    return {"application": ser.application(app),
            "availability_24h": {k: v for k, v in av.items() if k != "segments"},
            "open_incident": ser.alert(open_alert) if open_alert else None,
            "recent_events": [ser.heartbeat_event(e) for e in recent]}


@router.get("/applications/{app_id}/history")
def application_history(
    app_id: int,
    range: str = Query("24h", pattern="^(24h|7d|30d|custom)$"),
    start: datetime | None = None,
    end: datetime | None = None,
    event_type: str | None = Query(None, pattern="^(HEARTBEAT|STATUS_CHANGE|MONITOR_ERROR)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    scope: AccessScope = Depends(require_perm(P_READ)),
    db: Session = Depends(get_db),
):
    app = get_app(db, scope, app_id)
    rs, re_ = resolve_range(range, start, end)
    av = compute_availability(db, app.id, rs, re_, app.poll_interval_seconds or app.broker.poll_interval_seconds or _default_poll(db))
    q = db.query(HeartbeatEvent).filter(HeartbeatEvent.application_id == app.id, HeartbeatEvent.event_ts >= rs,
                                        HeartbeatEvent.event_ts <= re_)
    if event_type:
        q = q.filter(HeartbeatEvent.event_type == event_type)
    else:
        q = q.filter(HeartbeatEvent.event_type != HeartbeatEventType.HEARTBEAT)
    total = q.count()
    events = (q.order_by(HeartbeatEvent.event_ts.desc(), HeartbeatEvent.id.desc())
              .offset((page - 1) * page_size).limit(page_size).all())
    segments = [{**s, "start": s["start"].isoformat(), "end": s["end"].isoformat()} for s in av.pop("segments")]
    for inc in av["incidents"]:
        inc["triggered_at"] = inc["triggered_at"].isoformat()
        inc["resolved_at"] = inc["resolved_at"].isoformat() if inc["resolved_at"] else None
    av["start"], av["end"] = av["start"].isoformat(), av["end"].isoformat()
    return {"application": ser.application(app), "availability": av, "timeline": segments,
            "events": {"items": [ser.heartbeat_event(e) for e in events], "total": total, "page": page,
                       "page_size": page_size}}
