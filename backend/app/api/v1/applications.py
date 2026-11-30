from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, PageParams, client_ip, get_db, get_es, page_params, paginate, require_perm
from app.core.errors import AppError, BadRequest, Conflict, NotFound
from app.core.permissions import P_APP_WRITE, P_READ
from app.database.base import utcnow
from app.discovery.engine import ensure_state
from app.models import (
    Application,
    Broker,
    BrokerSource,
    HeartbeatEvent,
    HeartbeatState,
    Host,
    HostSourceMapping,
    MonitoringSchedule,
    SourceInvestigation,
)
from app.models.enums import AppStatus, ApprovalStatus, HeartbeatEventType
from app.integrations.elasticsearch.client import ESGateway
from app.schemas import serializers as ser
from app.schemas.common import ApplicationIn, ApplicationUpdate
from app.services import alerts as alert_svc
from app.services.audit import audit

router = APIRouter(prefix="/applications", tags=["Applications"])

SORTABLE = {
    "name": Application.name,
    "created_at": Application.created_at,
    "status": HeartbeatState.status,
    "last_heartbeat_at": HeartbeatState.last_heartbeat_at,
}


def get_app(db: Session, scope: AccessScope, app_id: int) -> Application:
    app = db.get(Application, app_id)
    if app is None:
        raise NotFound("Application")
    scope.require_broker(app.broker_id, "Application")
    return app


def _validate(db: Session, scope: AccessScope, broker_id: int, body: ApplicationIn | ApplicationUpdate) -> None:
    broker = db.get(Broker, broker_id)
    if broker is None:
        raise BadRequest("Broker does not exist")
    scope.require_broker(broker_id, "Broker")
    if body.broker_source_id is not None:
        bs = db.get(BrokerSource, body.broker_source_id)
        if bs is None or bs.broker_id != broker_id:
            raise BadRequest("broker_source_id must belong to the same broker")
    if body.host_id is not None:
        h = db.get(Host, body.host_id)
        if h is None:
            raise BadRequest("host_id does not exist")
        if h.broker_id not in (None, broker_id):
            raise BadRequest("Host belongs to a different broker")
    if body.schedule_id is not None and db.get(MonitoringSchedule, body.schedule_id) is None:
        raise BadRequest("schedule_id does not exist")


@router.get("")
def list_applications(
    p: PageParams = Depends(page_params),
    broker_id: int | None = None,
    status: str | None = Query(None, pattern="^(HEALTHY|UNHEALTHY|UNKNOWN|DISABLED|PENDING_APPROVAL)$"),
    enabled: bool | None = None,
    host_id: int | None = None,
    scope: AccessScope = Depends(require_perm(P_READ)),
    db: Session = Depends(get_db),
):
    q = db.query(Application).outerjoin(HeartbeatState, HeartbeatState.application_id == Application.id)
    q = scope.filter_brokers(q, Application.broker_id)
    if broker_id is not None:
        q = q.filter(Application.broker_id == broker_id)
    if status:
        q = q.filter(HeartbeatState.status == status)
    if enabled is not None:
        q = q.filter(Application.enabled.is_(enabled))
    if host_id is not None:
        q = q.filter(or_(Application.host_id == host_id, Application.id.in_(
            db.query(HostSourceMapping.application_id).filter(HostSourceMapping.host_id == host_id))))
    if p.q:
        q = q.filter(Application.name.ilike(f"%{p.q}%"))
    return paginate(q, p, SORTABLE, Application.name, ser.application)


@router.post("", status_code=201)
def create_application(body: ApplicationIn, request: Request, scope: AccessScope = Depends(require_perm(P_APP_WRITE)),
                       db: Session = Depends(get_db)):
    _validate(db, scope, body.broker_id, body)
    if db.query(Application).filter(Application.broker_id == body.broker_id, Application.name == body.name).first():
        raise Conflict(f"Application '{body.name}' already exists for this broker")
    app = Application(**body.model_dump(), approval_status=ApprovalStatus.APPROVED, created_by=scope.user.username)
    db.add(app)
    db.flush()
    ensure_state(db, app)
    audit(db, scope.user, "application.create", "application", app.id,
          {"broker_id": app.broker_id, "name": app.name}, client_ip(request))
    db.refresh(app)
    return ser.application(app)


@router.get("/{app_id}")
def get_application(app_id: int, scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    app = get_app(db, scope, app_id)
    hosts = (
        db.query(Host).join(HostSourceMapping, HostSourceMapping.host_id == Host.id)
        .filter(HostSourceMapping.application_id == app.id).distinct().all()
    )
    out = ser.application(app)
    out["source_hosts"] = [ser.host_ref(h) for h in hosts]
    return out


@router.put("/{app_id}")
def update_application(app_id: int, body: ApplicationUpdate, request: Request,
                       scope: AccessScope = Depends(require_perm(P_APP_WRITE)), db: Session = Depends(get_db)):
    app = get_app(db, scope, app_id)
    data = body.model_dump(exclude_unset=True)
    target_broker = data.get("broker_id") or app.broker_id
    _validate(db, scope, target_broker, body)
    new_name = data.get("name") or app.name
    if (target_broker, new_name) != (app.broker_id, app.name):
        if db.query(Application).filter(Application.broker_id == target_broker, Application.name == new_name,
                                         Application.id != app.id).first():
            raise Conflict(f"Application '{new_name}' already exists for this broker")
    for k, v in data.items():
        if k in ("broker_id", "name", "enabled") and v is None:
            continue
        setattr(app, k, v)
    db.flush()
    audit(db, scope.user, "application.update", "application", app.id, data, client_ip(request))
    db.refresh(app)
    return ser.application(app)


def _set_enabled(db: Session, app: Application, enabled: bool) -> None:
    app.enabled = enabled
    state = ensure_state(db, app)
    now = utcnow()
    if not enabled and state.status != AppStatus.DISABLED:
        db.add(HeartbeatEvent(application_id=app.id, event_type=HeartbeatEventType.STATUS_CHANGE, event_ts=now,
                              from_status=state.status, to_status=AppStatus.DISABLED,
                              details={"reason": "Monitoring disabled by administrator"}))
        alert_svc.resolve_by_key(db, f"hb_timeout:{app.id}", now, note="Monitoring disabled")
        state.status = AppStatus.DISABLED
        state.status_reason = "Monitoring disabled"
        state.last_status_change_at = now
    elif enabled and state.status == AppStatus.DISABLED:
        db.add(HeartbeatEvent(application_id=app.id, event_type=HeartbeatEventType.STATUS_CHANGE, event_ts=now,
                              from_status=AppStatus.DISABLED, to_status=AppStatus.UNKNOWN,
                              details={"reason": "Monitoring enabled; awaiting next poll"}))
        state.status = AppStatus.UNKNOWN
        state.status_reason = "Monitoring enabled; awaiting next poll"
        state.last_status_change_at = now
        state.last_poll_at = None


@router.post("/{app_id}/enable")
def enable_application(app_id: int, request: Request, scope: AccessScope = Depends(require_perm(P_APP_WRITE)),
                       db: Session = Depends(get_db)):
    app = get_app(db, scope, app_id)
    _set_enabled(db, app, True)
    audit(db, scope.user, "application.enable", "application", app.id, {}, client_ip(request))
    db.flush()
    db.refresh(app)
    return ser.application(app)


@router.post("/{app_id}/disable")
def disable_application(app_id: int, request: Request, scope: AccessScope = Depends(require_perm(P_APP_WRITE)),
                        db: Session = Depends(get_db)):
    app = get_app(db, scope, app_id)
    _set_enabled(db, app, False)
    audit(db, scope.user, "application.disable", "application", app.id, {}, client_ip(request))
    db.flush()
    db.refresh(app)
    return ser.application(app)


@router.delete("/{app_id}")
def delete_application(app_id: int, request: Request, scope: AccessScope = Depends(require_perm(P_APP_WRITE)),
                       db: Session = Depends(get_db)):
    app = get_app(db, scope, app_id)
    alert_svc.resolve_by_key(db, f"hb_timeout:{app.id}", utcnow(), note="Application deleted")
    audit(db, scope.user, "application.delete", "application", app.id,
          {"broker_id": app.broker_id, "name": app.name}, client_ip(request))
    db.delete(app)
    return {"message": "Application deleted"}


@router.get("/{app_id}/source-logs")
def application_source_logs(app_id: int, scope: AccessScope = Depends(require_perm(P_READ)),
                            db: Session = Depends(get_db)):
    """Observed log sources (from investigation scans) that match this application."""
    app = get_app(db, scope, app_id)
    rows = (
        db.query(SourceInvestigation)
        .filter(SourceInvestigation.application_name == app.name,
                or_(SourceInvestigation.broker_id == app.broker_id,
                    SourceInvestigation.suggested_broker_id == app.broker_id))
        .order_by(SourceInvestigation.last_seen_at.desc().nullslast())
        .limit(100)
        .all()
    )
    return {"items": [ser.source(r, include_sample=True) for r in rows]}


@router.get("/{app_id}/activity", summary="Past activity read from Elasticsearch (timeline + recent logs)")
def application_activity(app_id: int, days: int = Query(7), scope: AccessScope = Depends(require_perm(P_READ)),
                         db: Session = Depends(get_db), es: ESGateway = Depends(get_es)):
    from app.integrations.elasticsearch.client import ElasticsearchUnavailable
    from app.monitoring.engine import MonitorConfigError
    from app.monitoring.history import RANGES
    from app.monitoring.history import application_activity as activity

    app = db.get(Application, app_id)
    if app is None or not scope.can_see_broker(app.broker_id):
        raise NotFound("Application")
    if days not in RANGES:
        raise BadRequest("days must be one of 1, 7, 30, 90")
    try:
        return activity(db, es, app, days)
    except ElasticsearchUnavailable as exc:
        raise AppError(503, "elasticsearch_unavailable", "Elasticsearch is unavailable; past data cannot be read now") from exc
    except MonitorConfigError as exc:
        raise BadRequest(str(exc)) from exc
