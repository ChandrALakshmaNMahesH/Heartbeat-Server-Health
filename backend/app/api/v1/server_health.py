"""Server Health (Prometheus, read-only): per-broker server metrics, and the server list for Settings."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, client_ip, get_db, require_perm
from app.core.config import get_settings
from app.core.errors import AppError, BadRequest, NotFound
from app.core.permissions import P_READ, P_SERVER_HEALTH_READ, P_SETTINGS_MANAGE
from app.integrations.prometheus.client import PromGateway, PrometheusQueryError, PrometheusUnavailable, get_prom_gateway
from app.models import Broker
from app.monitoring import server_health as sh
from app.services.audit import audit
from app.services.settings_service import get_setting, set_setting

router = APIRouter(tags=["Server health"])


def get_prom() -> PromGateway:
    return get_prom_gateway()


def _down(exc: Exception) -> AppError:
    return AppError(503, "prometheus_unavailable", "Prometheus is not reachable; server metrics cannot be read now")


@router.get("/brokers/{broker_id}/server-health", summary="CPU, memory, storage, network... of the broker's servers")
def broker_server_health(broker_id: int, range: str = Query("1h"), scope: AccessScope = Depends(require_perm(P_SERVER_HEALTH_READ)),  # noqa: A002
                         db: Session = Depends(get_db), prom: PromGateway = Depends(get_prom)):
    b = db.get(Broker, broker_id)
    if b is None or not scope.can_see_broker(b.id):
        raise NotFound("Broker")
    if range not in sh.RANGES:
        raise BadRequest("range must be one of " + ", ".join(sh.RANGES))
    try:
        return sh.broker_health(db, prom, b.code, range)
    except PrometheusUnavailable as exc:
        raise _down(exc) from exc
    except PrometheusQueryError as exc:
        raise BadRequest(f"Prometheus query failed: {exc}") from exc


@router.get("/server-health", summary="Every server the user may see, across brokers (Overview)")
def all_server_health(range: str = Query("1h"), scope: AccessScope = Depends(require_perm(P_SERVER_HEALTH_READ)),  # noqa: A002
                      db: Session = Depends(get_db), prom: PromGateway = Depends(get_prom)):
    if range not in sh.RANGES:
        raise BadRequest("range must be one of " + ", ".join(sh.RANGES))
    codes = None if scope.can(P_SETTINGS_MANAGE) else {
        b.code for b in db.query(Broker).all() if scope.can_see_broker(b.id)}
    try:
        return sh.overview_health(db, prom, codes, range)
    except PrometheusUnavailable as exc:
        raise _down(exc) from exc
    except PrometheusQueryError as exc:
        raise BadRequest(f"Prometheus query failed: {exc}") from exc


@router.get("/server-health/servers/{server_id}/patterns", summary="Busiest hours and spikes of one server (CPU, memory)")
def server_patterns(server_id: str, days: int = Query(7), scope: AccessScope = Depends(require_perm(P_SERVER_HEALTH_READ)),
                    db: Session = Depends(get_db), prom: PromGateway = Depends(get_prom)):
    if days not in sh.PATTERN_DAYS:
        raise BadRequest("days must be one of " + ", ".join(map(str, sh.PATTERN_DAYS)))
    if not scope.can(P_SETTINGS_MANAGE):
        code = (dict(get_setting(db, "metrics.server_brokers") or {}).get(server_id) or "").upper()
        b = db.query(Broker).filter(Broker.code == code).one_or_none() if code else None
        if b is None or not scope.can_see_broker(b.id):
            raise NotFound("Server")
    try:
        out = sh.patterns(db, prom, server_id, days, get_settings().app_timezone)
    except PrometheusUnavailable as exc:
        raise _down(exc) from exc
    except PrometheusQueryError as exc:
        raise BadRequest(f"Prometheus query failed: {exc}") from exc
    if out is None:
        raise NotFound("Server")
    return out


@router.get("/servers", summary="Servers found in Prometheus, with the broker each one is shown under (admins)")
def list_servers(scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)), db: Session = Depends(get_db),
                 prom: PromGateway = Depends(get_prom)):
    try:
        return {"items": sh.list_servers(db, prom), "other_targets": sh.other_targets(prom)}
    except PrometheusUnavailable as exc:
        raise _down(exc) from exc
    except PrometheusQueryError as exc:
        raise BadRequest(f"Prometheus query failed: {exc}") from exc


class ServerNameIn(BaseModel):
    name: str = Field("", max_length=64)


@router.put("/servers/{server_id}/name", summary="Give a server a display name (empty = use its host name)")
def rename_server(server_id: str, body: ServerNameIn, request: Request,
                  scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)), db: Session = Depends(get_db),
                  prom: PromGateway = Depends(get_prom)):
    try:
        known = {s["id"] for s in sh.discover(prom)}
    except PrometheusUnavailable as exc:
        raise _down(exc) from exc
    names = dict(get_setting(db, "metrics.server_names") or {})
    if server_id not in known and server_id not in names:
        raise NotFound("Server")
    name = " ".join(body.name.split())
    if name:
        names[server_id] = name
    else:
        names.pop(server_id, None)
    set_setting(db, "metrics.server_names", names, scope.user.username)
    audit(db, scope.user, "server.rename", "server", server_id, {"name": name or None}, client_ip(request))
    sh.clear_cache()
    return {"id": server_id, "name": name or None}
