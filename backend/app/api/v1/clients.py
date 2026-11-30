"""Client codes found in each broker's logs, and every log line of one client."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, get_db, get_es, require_perm
from app.core.errors import AppError, BadRequest, NotFound
from app.core.permissions import P_LOGS_READ, P_SETTINGS_MANAGE
from app.integrations.elasticsearch.client import ElasticsearchUnavailable, ESGateway
from app.models import Broker, ClientCode
from app.monitoring import log_scan

router = APIRouter(tags=["Clients"])


def _utc(t: datetime) -> datetime:
    from datetime import timezone as _tz
    return t.replace(tzinfo=_tz.utc) if t.tzinfo is None else t.astimezone(_tz.utc)


def _broker(db: Session, scope: AccessScope, broker_id: int) -> Broker:
    b = db.get(Broker, broker_id)
    if b is None or not scope.can_see_broker(b.id):
        raise NotFound("Broker")
    return b


@router.get("/brokers/{broker_id}/clients", summary="Client codes seen in this broker's logs")
def list_clients(broker_id: int, q: str | None = None, since: datetime | None = None, until: datetime | None = None,
                 scope: AccessScope = Depends(require_perm(P_LOGS_READ)), db: Session = Depends(get_db)):
    """`since` / `until`: only clients active in that period (seen at least once in it)."""
    b = _broker(db, scope, broker_id)
    query = db.query(ClientCode).filter(ClientCode.broker_id == b.id)
    if since is not None:
        query = query.filter(ClientCode.last_seen_at >= _utc(since))
    if until is not None:
        query = query.filter(ClientCode.first_seen_at <= _utc(until))
    if q:
        query = query.filter(ClientCode.code.ilike(f"%{q.strip()}%"))
    rows = query.order_by(ClientCode.last_seen_at.desc()).limit(2000).all()
    return {"broker_code": b.code, "total": len(rows), "items": [
        {"code": r.code, "applications": r.applications, "first_seen_at": r.first_seen_at.isoformat(),
         "last_seen_at": r.last_seen_at.isoformat(), "lines": r.lines} for r in rows]}


@router.get("/brokers/{broker_id}/clients/find", summary="Find clients by any detail in their log lines (order no., symbol ...)")
def find_clients(broker_id: int, q: str = Query(..., min_length=1, max_length=100), days: int = Query(7, ge=1, le=90),
                 since: datetime | None = None, until: datetime | None = None,
                 scope: AccessScope = Depends(require_perm(P_LOGS_READ)), db: Session = Depends(get_db),
                 es: ESGateway = Depends(get_es)):
    b = _broker(db, scope, broker_id)
    if since and until and until <= since:
        raise BadRequest("The end of the period must be after its start")
    if not q.strip():
        raise BadRequest("Type something to search")
    try:
        return log_scan.find_clients(db, es, b, q.strip(), days, since=_utc(since) if since else None,
                                     until=_utc(until) if until else None)
    except ElasticsearchUnavailable as exc:
        raise AppError(503, "elasticsearch_unavailable", "Elasticsearch is unavailable; logs cannot be read now") from exc


@router.get("/brokers/{broker_id}/clients/{code}/logs", summary="Every log line of this broker that mentions the client")
def client_logs(broker_id: int, code: str, days: int = Query(7, ge=1, le=90), app: str | None = None,
                scope: AccessScope = Depends(require_perm(P_LOGS_READ)), db: Session = Depends(get_db),
                es: ESGateway = Depends(get_es)):
    b = _broker(db, scope, broker_id)
    code = code.strip()
    if not code or len(code) > 64:
        raise BadRequest("Give a client code")
    try:
        out = log_scan.client_logs(db, es, b, code, days, app)
    except ElasticsearchUnavailable as exc:
        raise AppError(503, "elasticsearch_unavailable", "Elasticsearch is unavailable; logs cannot be read now") from exc
    row = db.query(ClientCode).filter_by(broker_id=b.id, code=code).one_or_none()
    out["known"] = row is not None
    return out


@router.get("/brokers/{broker_id}/general-logs", summary="This broker's log lines that belong to no client (latest 300)")
def general_logs(broker_id: int, days: int = Query(1, ge=1, le=90), app: str | None = None,
                 q: str | None = Query(None, max_length=100), errors: bool = False, heartbeats: bool = False,
                 scope: AccessScope = Depends(require_perm(P_LOGS_READ)), db: Session = Depends(get_db),
                 es: ESGateway = Depends(get_es)):
    b = _broker(db, scope, broker_id)
    try:
        return log_scan.general_logs(db, es, b, days, app, q, errors, hide_heartbeats=not heartbeats)
    except ElasticsearchUnavailable as exc:
        raise AppError(503, "elasticsearch_unavailable", "Elasticsearch is unavailable; logs cannot be read now") from exc


class PatternTestIn(BaseModel):
    kind: str = Field(..., pattern="^(clients|versions)$")
    pattern: str = Field(..., min_length=1, max_length=300)
    keyword: str = Field(..., min_length=1, max_length=64)
    hours: int = Field(24, ge=1, le=168)


@router.post("/log-patterns/test", summary="What a client-code or version pattern finds in recent logs (admins)")
def test_log_pattern(body: PatternTestIn, scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)),
                     db: Session = Depends(get_db), es: ESGateway = Depends(get_es)):
    import re
    try:
        rx = re.compile(body.pattern)
    except re.error as exc:
        raise BadRequest(f"Not a valid pattern: {exc}") from exc
    if body.kind == "versions" and rx.groups < 1:
        raise BadRequest("The version pattern needs one group ( ) around the version number")
    try:
        return {"items": log_scan.test_pattern(db, es, body.kind, body.pattern, body.keyword, body.hours)}
    except ElasticsearchUnavailable as exc:
        raise AppError(503, "elasticsearch_unavailable", "Elasticsearch is unavailable") from exc
