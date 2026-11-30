from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, PageParams, client_ip, get_db, page_params, paginate, require_perm
from app.core.errors import Conflict, NotFound
from app.core.permissions import P_ALERT_ACK, P_READ
from app.database.base import utcnow
from app.models import Alert
from app.models.enums import AlertStatus
from app.schemas import serializers as ser
from app.schemas.common import AcknowledgeIn
from app.services.audit import audit

router = APIRouter(prefix="/alerts", tags=["Alerts"])

SORT = {"triggered_at": Alert.triggered_at, "last_updated_at": Alert.last_updated_at, "severity": Alert.severity,
        "resolved_at": Alert.resolved_at}


def _scoped(db: Session, scope: AccessScope):
    q = db.query(Alert)
    if not scope.is_super:
        # platform-level alerts (no broker) are visible to everyone: they explain monitoring gaps
        q = q.filter(or_(Alert.broker_id.in_(scope.broker_ids or [-1]), Alert.broker_id.is_(None)))
    return q


def _filters(q, broker_id, application_id, alert_type, severity, acknowledged, start, end, p):
    if broker_id:
        q = q.filter(Alert.broker_id == broker_id)
    if application_id:
        q = q.filter(Alert.application_id == application_id)
    if alert_type:
        q = q.filter(Alert.alert_type == alert_type)
    if severity:
        q = q.filter(Alert.severity == severity)
    if acknowledged is not None:
        q = q.filter(Alert.acknowledged.is_(acknowledged))
    if start:
        q = q.filter(Alert.triggered_at >= start)
    if end:
        q = q.filter(Alert.triggered_at <= end)
    if p.q:
        like = f"%{p.q}%"
        q = q.filter(or_(Alert.title.ilike(like), Alert.description.ilike(like), Alert.source_host.ilike(like)))
    return q


@router.get("")
def active_alerts(
    p: PageParams = Depends(page_params),
    broker_id: int | None = None,
    application_id: int | None = None,
    alert_type: str | None = Query(None, max_length=48),
    severity: str | None = Query(None, pattern="^(CRITICAL|WARNING|INFO)$"),
    acknowledged: bool | None = None,
    scope: AccessScope = Depends(require_perm(P_READ)),
    db: Session = Depends(get_db),
):
    q = _scoped(db, scope).filter(Alert.status == AlertStatus.OPEN)
    q = _filters(q, broker_id, application_id, alert_type, severity, acknowledged, None, None, p)
    return paginate(q, p, SORT, Alert.triggered_at, ser.alert)


@router.get("/history")
def alert_history(
    p: PageParams = Depends(page_params),
    status: str | None = Query(None, pattern="^(OPEN|RESOLVED)$"),
    broker_id: int | None = None,
    application_id: int | None = None,
    alert_type: str | None = Query(None, max_length=48),
    severity: str | None = Query(None, pattern="^(CRITICAL|WARNING|INFO)$"),
    acknowledged: bool | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    scope: AccessScope = Depends(require_perm(P_READ)),
    db: Session = Depends(get_db),
):
    q = _scoped(db, scope)
    if status:
        q = q.filter(Alert.status == status)
    q = _filters(q, broker_id, application_id, alert_type, severity, acknowledged, start, end, p)
    return paginate(q, p, SORT, Alert.triggered_at, ser.alert)


def _get(db: Session, scope: AccessScope, alert_id: int) -> Alert:
    a = _scoped(db, scope).filter(Alert.id == alert_id).one_or_none()
    if a is None:
        raise NotFound("Alert")
    return a


@router.get("/{alert_id}")
def get_alert(alert_id: int, scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    a = _get(db, scope, alert_id)
    out = ser.alert(a)
    related = db.query(Alert).filter(or_(Alert.related_alert_id == a.id, Alert.id == a.related_alert_id)).all()
    out["related"] = [ser.alert(r) for r in related]
    return out


@router.post("/{alert_id}/acknowledge")
def acknowledge(alert_id: int, body: AcknowledgeIn, request: Request,
                scope: AccessScope = Depends(require_perm(P_ALERT_ACK)), db: Session = Depends(get_db)):
    a = _get(db, scope, alert_id)
    if a.broker_id is None and not scope.is_super:
        from app.core.errors import Forbidden

        raise Forbidden("Only a Super Admin can acknowledge platform alerts")
    if a.acknowledged:
        raise Conflict(f"Alert already acknowledged by {a.acknowledged_by}")
    a.acknowledged = True
    a.acknowledged_by = scope.user.username
    a.acknowledged_at = utcnow()
    a.acknowledgement_note = body.note
    audit(db, scope.user, "alert.acknowledge", "alert", a.id, {"note": body.note}, client_ip(request))
    return ser.alert(a)

