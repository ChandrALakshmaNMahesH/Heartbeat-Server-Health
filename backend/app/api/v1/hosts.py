from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, PageParams, client_ip, get_db, page_params, paginate, require_perm
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.permissions import P_HOST_WRITE, P_READ
from app.database.base import utcnow
from app.models import Application, Broker, Host, HostSourceMapping, SourceInvestigation
from app.models.enums import MappingStatus
from app.schemas import serializers as ser
from app.schemas.common import HostIn, HostUpdate
from app.services.audit import audit

router = APIRouter(prefix="/hosts", tags=["Hosts"])


def _get(db: Session, scope: AccessScope, host_id: int) -> Host:
    h = db.get(Host, host_id)
    if h is None:
        raise NotFound("Host")
    if not scope.is_super:
        scope.require_broker(h.broker_id, "Host")
    return h


def _extra(db: Session, h: Host) -> dict:
    apps = (
        db.query(Application.id, Application.name, Application.broker_id)
        .join(HostSourceMapping, HostSourceMapping.application_id == Application.id)
        .filter(HostSourceMapping.host_id == h.id).distinct().all()
    )
    pinned = db.query(Application.id, Application.name, Application.broker_id).filter(Application.host_id == h.id).all()
    seen = {}
    for a in list(apps) + list(pinned):
        seen[a.id] = {"id": a.id, "name": a.name, "broker_id": a.broker_id}
    n_sources = db.query(func.count(HostSourceMapping.id)).filter(HostSourceMapping.host_id == h.id).scalar()
    return {"applications": list(seen.values()), "source_count": n_sources}


@router.get("")
def list_hosts(
    p: PageParams = Depends(page_params),
    broker_id: int | None = None,
    mapping_status: str | None = Query(None, pattern="^(UNMAPPED|CONFIRMED|CONFLICTING)$"),
    unassigned: bool = False,
    scope: AccessScope = Depends(require_perm(P_READ)),
    db: Session = Depends(get_db),
):
    q = db.query(Host)
    if not scope.is_super:
        q = scope.filter_brokers(q, Host.broker_id)  # unassigned hosts are Super Admin only
    if broker_id is not None:
        q = q.filter(Host.broker_id == broker_id)
    if unassigned:
        q = q.filter(Host.broker_id.is_(None))
    if mapping_status:
        q = q.filter(Host.mapping_status == mapping_status)
    if p.q:
        like = f"%{p.q}%"
        q = q.filter(or_(Host.hostname.ilike(like), Host.private_ip.ilike(like), Host.public_ip.ilike(like),
                         Host.agent_name.ilike(like)))
    page = paginate(q, p, {"hostname": Host.hostname, "last_seen_at": Host.last_seen_at,
                           "first_seen_at": Host.first_seen_at}, Host.last_seen_at, lambda h: h)
    page["items"] = [ser.host(h, _extra(db, h)) for h in page["items"]]
    return page


@router.post("", status_code=201)
def create_host(body: HostIn, request: Request, scope: AccessScope = Depends(require_perm(P_HOST_WRITE)),
                db: Session = Depends(get_db)):
    if body.broker_id is not None:
        if db.get(Broker, body.broker_id) is None:
            raise BadRequest("Broker does not exist")
        scope.require_broker(body.broker_id, "Broker")
    elif not scope.is_super:
        raise BadRequest("broker_id is required")
    key = body.hostname.strip().lower()
    if db.query(Host).filter(Host.hostname == key).first():
        raise Conflict("A host with this hostname already exists")
    h = Host(hostname=key, display_name=body.hostname.strip(), private_ip=body.private_ip, public_ip=body.public_ip,
             broker_id=body.broker_id, environment=body.environment, os_name=body.os_name, notes=body.notes,
             ip_addresses=[ip for ip in (body.private_ip, body.public_ip) if ip], source_indices=[],
             discovery_status="MANUAL",
             mapping_status=MappingStatus.CONFIRMED if body.broker_id else MappingStatus.UNMAPPED,
             enriched_by=scope.user.username, enriched_at=utcnow())
    db.add(h)
    db.flush()
    audit(db, scope.user, "host.create", "host", h.id, body.model_dump(), client_ip(request))
    return ser.host(h, _extra(db, h))


@router.get("/{host_id}")
def get_host(host_id: int, scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    h = _get(db, scope, host_id)
    sources = (
        db.query(SourceInvestigation)
        .join(HostSourceMapping, HostSourceMapping.source_investigation_id == SourceInvestigation.id)
        .filter(HostSourceMapping.host_id == h.id)
        .order_by(SourceInvestigation.last_seen_at.desc().nullslast()).limit(200).all()
    )
    return ser.host(h, {**_extra(db, h), "sources": [ser.source(s) for s in sources]})


@router.put("/{host_id}")
def update_host(host_id: int, body: HostUpdate, request: Request,
                scope: AccessScope = Depends(require_perm(P_HOST_WRITE)), db: Session = Depends(get_db)):
    h = _get(db, scope, host_id)
    data = body.model_dump(exclude_unset=True)
    if "broker_id" in data:
        if data["broker_id"] is not None:
            if db.get(Broker, data["broker_id"]) is None:
                raise BadRequest("Broker does not exist")
            scope.require_broker(data["broker_id"], "Broker")
        elif not scope.is_super:
            raise BadRequest("Only a Super Admin can unassign a host from its broker")
        h.broker_id = data["broker_id"]
        h.mapping_status = MappingStatus.CONFIRMED if data["broker_id"] else MappingStatus.UNMAPPED
    if data.get("hostname"):
        key = data["hostname"].strip().lower()
        if key != h.hostname and db.query(Host).filter(Host.hostname == key).first():
            raise Conflict("A host with this hostname already exists")
        h.hostname, h.display_name = key, data["hostname"].strip()
    for f in ("private_ip", "public_ip", "environment", "os_name", "notes"):
        if f in data:
            setattr(h, f, data[f])
    h.enriched_by = scope.user.username
    h.enriched_at = utcnow()
    db.flush()
    audit(db, scope.user, "host.update", "host", h.id, data, client_ip(request))
    return ser.host(h, _extra(db, h))


@router.delete("/{host_id}")
def delete_host(host_id: int, request: Request, scope: AccessScope = Depends(require_perm(P_HOST_WRITE)),
                db: Session = Depends(get_db)):
    h = _get(db, scope, host_id)
    audit(db, scope.user, "host.delete", "host", h.id, {"hostname": h.hostname}, client_ip(request))
    db.delete(h)
    return {"message": "Host deleted (it will reappear if discovery observes it again)"}
