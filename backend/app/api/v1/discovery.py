from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, PageParams, client_ip, get_db, get_es, page_params, paginate, require_perm
from app.core.errors import AppError, Conflict, NotFound, ServiceUnavailable
from app.core.permissions import P_DISCOVERY_APPROVE, P_DISCOVERY_SCAN, P_READ
from app.database.base import utcnow
from app.discovery.engine import approve, reject, run_discovery
from app.integrations.elasticsearch.client import ElasticsearchQueryError, ElasticsearchUnavailable, ESGateway
from app.models import DiscoveryRecord, ScanRun
from app.models.enums import ScanKind, ScanStatus
from app.schemas import serializers as ser
from app.schemas.common import DiscoveryApproveIn, DiscoveryRejectIn
from app.services.audit import audit
from app.source_investigation.service import ScanAlreadyRunning

router = APIRouter(prefix="/discovery", tags=["Discovery"])


def _scoped(db: Session, scope: AccessScope):
    q = db.query(DiscoveryRecord)
    if not scope.is_super:
        if not scope.broker_ids:
            return q.filter(DiscoveryRecord.id < 0)
        q = q.filter(or_(DiscoveryRecord.suggested_broker_id.in_(scope.broker_ids),
                         DiscoveryRecord.assigned_broker_id.in_(scope.broker_ids)))
    return q


@router.get("")
def list_discoveries(
    p: PageParams = Depends(page_params),
    status: str | None = Query(None, pattern="^(PENDING_APPROVAL|APPROVED|REJECTED)$"),
    record_type: str | None = Query(None, pattern="^(NEW_APPLICATION|NEW_SOURCE|UNKNOWN_BROKER)$"),
    broker_id: int | None = None,
    scope: AccessScope = Depends(require_perm(P_READ)),
    db: Session = Depends(get_db),
):
    q = _scoped(db, scope)
    if status:
        q = q.filter(DiscoveryRecord.status == status)
    if record_type:
        q = q.filter(DiscoveryRecord.record_type == record_type)
    if broker_id:
        q = q.filter(or_(DiscoveryRecord.suggested_broker_id == broker_id, DiscoveryRecord.assigned_broker_id == broker_id))
    if p.q:
        like = f"%{p.q}%"
        q = q.filter(or_(DiscoveryRecord.application_name.ilike(like), DiscoveryRecord.hostname.ilike(like),
                         DiscoveryRecord.index_pattern.ilike(like), DiscoveryRecord.broker_value.ilike(like)))
    page = paginate(q, p, {"last_seen_at": DiscoveryRecord.last_seen_at, "first_seen_at": DiscoveryRecord.first_seen_at,
                           "application_name": DiscoveryRecord.application_name},
                    DiscoveryRecord.last_seen_at, ser.discovery)
    counts = dict(_scoped(db, scope).with_entities(DiscoveryRecord.status, func.count()).group_by(DiscoveryRecord.status).all())
    page["status_counts"] = counts
    return page


@router.get("/runs")
def discovery_runs(p: PageParams = Depends(page_params), scope: AccessScope = Depends(require_perm(P_READ)),
                   db: Session = Depends(get_db)):
    q = db.query(ScanRun).filter(ScanRun.kind == ScanKind.DISCOVERY)
    return paginate(q, p, {"started_at": ScanRun.started_at}, ScanRun.started_at, ser.scan_run)


@router.get("/{record_id}")
def get_discovery(record_id: int, scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    rec = _scoped(db, scope).filter(DiscoveryRecord.id == record_id).one_or_none()
    if rec is None:
        raise NotFound("Discovery record")
    return ser.discovery(rec, include_sample=True)


@router.post("/scan")
def scan_now(request: Request, scope: AccessScope = Depends(require_perm(P_DISCOVERY_SCAN)),
             db: Session = Depends(get_db), es: ESGateway = Depends(get_es)):
    try:
        run = run_discovery(db, es, triggered_by=scope.user.username)
    except ScanAlreadyRunning as exc:
        raise Conflict(str(exc)) from exc
    except (ElasticsearchUnavailable, ElasticsearchQueryError) as exc:
        db.rollback()
        db.add(ScanRun(kind=ScanKind.DISCOVERY, status=ScanStatus.FAILED, started_at=utcnow(), finished_at=utcnow(),
                       error=str(exc)[:2000], triggered_by=scope.user.username))
        db.commit()
        if isinstance(exc, ElasticsearchUnavailable):
            raise ServiceUnavailable(f"Elasticsearch unavailable: {exc}", code="elasticsearch_unavailable") from exc
        raise AppError(400, "elasticsearch_query_error", str(exc)) from exc
    audit(db, scope.user, "discovery.scan", "scan_run", run.id, {}, client_ip(request))
    return ser.scan_run(run)


@router.post("/{record_id}/approve")
def approve_discovery(record_id: int, body: DiscoveryApproveIn, request: Request,
                      scope: AccessScope = Depends(require_perm(P_DISCOVERY_APPROVE)), db: Session = Depends(get_db)):
    rec = db.get(DiscoveryRecord, record_id)
    if rec is None:
        raise NotFound("Discovery record")
    target = body.broker_id or rec.suggested_broker_id
    if not scope.is_super:
        # Broker admins only see/approve records suggested for their brokers, into their brokers.
        scope.require_broker(rec.suggested_broker_id, "Discovery record")
        scope.require_broker(target, "Broker")
        scope.require_approve(target)
    app = approve(db, rec, scope.user, target, application_name=body.application_name,
                  poll_interval_seconds=body.poll_interval_seconds, timeout_seconds=body.timeout_seconds,
                  expected_heartbeat_message=body.expected_heartbeat_message, ip=client_ip(request))
    db.refresh(rec)
    return {"discovery": ser.discovery(rec), "application": ser.application(app)}


@router.post("/{record_id}/reject")
def reject_discovery(record_id: int, body: DiscoveryRejectIn, request: Request,
                     scope: AccessScope = Depends(require_perm(P_DISCOVERY_APPROVE)), db: Session = Depends(get_db)):
    rec = db.get(DiscoveryRecord, record_id)
    if rec is None:
        raise NotFound("Discovery record")
    if not scope.is_super:
        scope.require_broker(rec.suggested_broker_id, "Discovery record")
        scope.require_approve(rec.suggested_broker_id)
    reject(db, rec, scope.user, body.reason, client_ip(request))
    return ser.discovery(rec)
