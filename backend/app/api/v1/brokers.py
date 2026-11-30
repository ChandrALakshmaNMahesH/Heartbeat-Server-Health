from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, PageParams, client_ip, get_db, page_params, paginate, require_perm
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.permissions import P_BROKER_CREATE, P_BROKER_DELETE, P_BROKER_UPDATE, P_READ
from app.models import (
    Alert,
    Application,
    Broker,
    BrokerSource,
    HeartbeatState,
    Host,
    MonitoringSchedule,
    SourceInvestigation,
)
from app.schemas import serializers as ser
from app.schemas.common import BrokerIn, BrokerSourceIn, BrokerUpdate
from app.services.audit import audit
from app.source_investigation.service import recompute_identification

router = APIRouter(prefix="/brokers", tags=["Brokers"])


def _get(db: Session, scope: AccessScope, broker_id: int) -> Broker:
    b = db.get(Broker, broker_id)
    if b is None:
        raise NotFound("Broker")
    scope.require_broker(b.id, "Broker")
    return b


def _counts(db: Session, broker_ids: list[int]) -> dict[int, dict]:
    out: dict[int, dict] = {bid: {"applications": 0, "status_counts": {}} for bid in broker_ids}
    if not broker_ids:
        return out
    for bid, status, n in (
        db.query(Application.broker_id, HeartbeatState.status, func.count())
        .outerjoin(HeartbeatState, HeartbeatState.application_id == Application.id)
        .filter(Application.broker_id.in_(broker_ids))
        .group_by(Application.broker_id, HeartbeatState.status)
    ):
        out[bid]["applications"] += n
        out[bid]["status_counts"][status or "UNKNOWN"] = n
    for bid, n in db.query(Host.broker_id, func.count()).filter(Host.broker_id.in_(broker_ids)).group_by(Host.broker_id):
        out[bid]["hosts"] = n
    for bid, n in (
        db.query(Alert.broker_id, func.count()).filter(Alert.broker_id.in_(broker_ids), Alert.status == "OPEN")
        .group_by(Alert.broker_id)
    ):
        out[bid]["open_alerts"] = n
    for c in out.values():
        sc = c["status_counts"]
        c.setdefault("hosts", 0)
        c.setdefault("open_alerts", 0)
        if sc.get("UNHEALTHY"):
            c["health"] = "UNHEALTHY"
        elif sc.get("HEALTHY"):
            c["health"] = "HEALTHY"
        else:
            c["health"] = "PENDING"
    return out


def _validate_refs(db: Session, body: BrokerIn | BrokerUpdate) -> None:
    if body.schedule_id is not None and db.get(MonitoringSchedule, body.schedule_id) is None:
        raise BadRequest("schedule_id does not exist")


def _apply_sources(db: Session, broker: Broker, sources: list[BrokerSourceIn]) -> None:
    seen = set()
    for s in sources:
        key = (s.index_pattern, s.identity_field, s.identity_value)
        if key in seen:
            raise BadRequest(f"Duplicate source rule: {key}")
        if bool(s.identity_field) != bool(s.identity_value):
            raise BadRequest("identity_field and identity_value must be set together")
        seen.add(key)
    broker.sources.clear()
    db.flush()
    for s in sources:
        broker.sources.append(BrokerSource(**s.model_dump()))


@router.get("")
def list_brokers(
    p: PageParams = Depends(page_params),
    enabled: bool | None = None,
    environment: str | None = Query(None, max_length=32),
    scope: AccessScope = Depends(require_perm(P_READ)),
    db: Session = Depends(get_db),
):
    q = scope.filter_brokers(db.query(Broker), Broker.id)
    if enabled is not None:
        q = q.filter(Broker.enabled.is_(enabled))
    if environment:
        q = q.filter(Broker.environment == environment)
    if p.q:
        like = f"%{p.q}%"
        q = q.filter(or_(Broker.name.ilike(like), Broker.code.ilike(like)))
    page = paginate(q, p, {"name": Broker.name, "code": Broker.code, "created_at": Broker.created_at},
                    Broker.name, lambda b: b)
    counts = _counts(db, [b.id for b in page["items"]])
    page["items"] = [ser.broker(b, counts.get(b.id)) for b in page["items"]]
    return page


@router.post("", status_code=201)
def create_broker(body: BrokerIn, request: Request, scope: AccessScope = Depends(require_perm(P_BROKER_CREATE)),
                  db: Session = Depends(get_db)):
    if db.query(Broker).filter(or_(func.lower(Broker.code) == body.code.lower(),
                                   func.lower(Broker.name) == body.name.lower())).first():
        raise Conflict("A broker with this code or name already exists")
    _validate_refs(db, body)
    data = body.model_dump(exclude={"sources"})
    broker = Broker(**data, created_by=scope.user.username)
    db.add(broker)
    db.flush()
    if body.sources:
        _apply_sources(db, broker, body.sources)
    db.flush()
    recompute_identification(db)
    audit(db, scope.user, "broker.create", "broker", broker.id, {"code": broker.code, "name": broker.name},
          client_ip(request))
    db.refresh(broker)
    return ser.broker(broker, _counts(db, [broker.id])[broker.id])


@router.get("/{broker_id}")
def get_broker(broker_id: int, scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    b = _get(db, scope, broker_id)
    return ser.broker(b, _counts(db, [b.id])[b.id])


@router.put("/{broker_id}")
def update_broker(broker_id: int, body: BrokerUpdate, request: Request,
                  scope: AccessScope = Depends(require_perm(P_BROKER_UPDATE)), db: Session = Depends(get_db)):
    b = _get(db, scope, broker_id)
    _validate_refs(db, body)
    data = body.model_dump(exclude_unset=True, exclude={"sources"})
    if not scope.is_super:
        data.pop("code", None)  # broker identity is a Super Admin decision
    if "code" in data and data["code"] and data["code"].lower() != b.code.lower():
        if db.query(Broker).filter(func.lower(Broker.code) == data["code"].lower(), Broker.id != b.id).first():
            raise Conflict("Broker code already in use")
    if "name" in data and data["name"] and data["name"].lower() != b.name.lower():
        if db.query(Broker).filter(func.lower(Broker.name) == data["name"].lower(), Broker.id != b.id).first():
            raise Conflict("Broker name already in use")
    for k, v in data.items():
        if k in ("code", "name") and v is None:
            continue
        setattr(b, k, v)
    if body.sources is not None:
        _apply_sources(db, b, body.sources)
    db.flush()
    recompute_identification(db)
    audit(db, scope.user, "broker.update", "broker", b.id, {**data, "sources_updated": body.sources is not None},
          client_ip(request))
    db.refresh(b)
    return ser.broker(b, _counts(db, [b.id])[b.id])


@router.post("/{broker_id}/enable")
def enable_broker(broker_id: int, request: Request, scope: AccessScope = Depends(require_perm(P_BROKER_UPDATE)),
                  db: Session = Depends(get_db)):
    b = _get(db, scope, broker_id)
    b.enabled = True
    audit(db, scope.user, "broker.enable", "broker", b.id, {}, client_ip(request))
    return ser.broker(b)


@router.post("/{broker_id}/disable")
def disable_broker(broker_id: int, request: Request, scope: AccessScope = Depends(require_perm(P_BROKER_UPDATE)),
                   db: Session = Depends(get_db)):
    b = _get(db, scope, broker_id)
    b.enabled = False
    audit(db, scope.user, "broker.disable", "broker", b.id, {}, client_ip(request))
    return ser.broker(b)


@router.delete("/{broker_id}")
def delete_broker(
    broker_id: int,
    request: Request,
    confirm: str = Query(..., description="Must equal the broker code to confirm deletion"),
    scope: AccessScope = Depends(require_perm(P_BROKER_DELETE)),
    db: Session = Depends(get_db),
):
    b = _get(db, scope, broker_id)
    if confirm != b.code:
        raise BadRequest("Confirmation does not match the broker code")
    n_apps = db.query(func.count(Application.id)).filter(Application.broker_id == b.id).scalar()
    audit(db, scope.user, "broker.delete", "broker", b.id, {"code": b.code, "applications_deleted": n_apps},
          client_ip(request))
    db.query(SourceInvestigation).filter(SourceInvestigation.broker_id == b.id).update(
        {"broker_id": None, "mapping_status": "UNMAPPED"}, synchronize_session=False)
    db.delete(b)
    db.flush()
    recompute_identification(db)
    return {"message": f"Broker {b.code} deleted with {n_apps} application(s)"}


@router.get("/{broker_id}/applications")
def broker_applications(broker_id: int, p: PageParams = Depends(page_params),
                        scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    _get(db, scope, broker_id)
    q = db.query(Application).filter(Application.broker_id == broker_id)
    if p.q:
        q = q.filter(Application.name.ilike(f"%{p.q}%"))
    return paginate(q, p, {"name": Application.name}, Application.name, ser.application)


@router.get("/{broker_id}/hosts")
def broker_hosts(broker_id: int, p: PageParams = Depends(page_params),
                 scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    _get(db, scope, broker_id)
    q = db.query(Host).filter(Host.broker_id == broker_id)
    return paginate(q, p, {"hostname": Host.hostname, "last_seen_at": Host.last_seen_at}, Host.hostname, ser.host)


@router.get("/{broker_id}/sources")
def broker_source_mappings(broker_id: int, p: PageParams = Depends(page_params),
                           scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    _get(db, scope, broker_id)
    q = db.query(SourceInvestigation).filter(
        or_(SourceInvestigation.broker_id == broker_id, SourceInvestigation.suggested_broker_id == broker_id))
    return paginate(q, p, {"last_seen_at": SourceInvestigation.last_seen_at}, SourceInvestigation.last_seen_at,
                    ser.source)
