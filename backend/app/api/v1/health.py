from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import __version__
from app.api.deps import AccessScope, get_db, get_es, require_perm
from app.core.config import get_settings
from app.core.permissions import P_READ
from app.database.session import db_ping
from app.integrations.elasticsearch.client import ESGateway
from app.models import Alert, HeartbeatState, ScanRun, WorkerStatus
from app.models.enums import AlertStatus, ScanKind
from app.schemas import serializers as ser

router = APIRouter(tags=["System"])


def _iso(v):
    return v.astimezone(timezone.utc).isoformat() if v else None


@router.get("/health")
def liveness():
    """Unauthenticated liveness probe (used by nginx/systemd checks). Reveals no internals."""
    ok, _ = db_ping()
    return {"status": "ok" if ok else "degraded", "version": __version__}


def es_status(es: ESGateway, detail: bool = False) -> dict:
    """Connection state only. Cluster name/version are shown to Super Admins only; no URL,
    address or credential is ever returned."""
    from app.integrations.elasticsearch.client import scrub

    try:
        info = es.info()
        out = {"status": "UP"}
        if detail:
            out.update(cluster_name=info.get("cluster_name"), version=(info.get("version") or {}).get("number"))
        return out
    except Exception as exc:  # noqa: BLE001
        return {"status": "DOWN", "error": scrub(str(exc))[:300] if detail else "Elasticsearch unavailable"}


def worker_rows(db: Session) -> dict:
    s = get_settings()
    now = datetime.now(timezone.utc)
    out = {}
    for w in db.query(WorkerStatus).all():
        stale = w.last_heartbeat_at is None or (now - w.last_heartbeat_at).total_seconds() > s.worker_stale_after_seconds
        out[w.name] = {
            "status": "STALE" if stale else w.status, "last_heartbeat_at": _iso(w.last_heartbeat_at),
            "last_success_at": _iso(w.last_success_at), "last_error": w.last_error,
            "last_error_at": _iso(w.last_error_at), "started_at": _iso(w.started_at), "details": w.details,
        }
    for name in ("heartbeat", "discovery", "maintenance"):
        out.setdefault(name, {"status": "NOT_STARTED", "last_heartbeat_at": None, "details": {}})
    return out


@router.get("/health/system")
def system_health(scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db),
                  es: ESGateway = Depends(get_es)):
    s = get_settings()
    db_ok, db_err = db_ping()
    workers = worker_rows(db)
    last_poll = db.query(func.max(HeartbeatState.last_successful_poll_at)).scalar()
    last_disc = (
        db.query(ScanRun).filter(ScanRun.kind == ScanKind.DISCOVERY).order_by(ScanRun.started_at.desc()).first()
    )
    open_platform = (
        db.query(Alert).filter(Alert.status == AlertStatus.OPEN, Alert.application_id.is_(None))
        .order_by(Alert.triggered_at.desc()).limit(10).all()
    )
    errors = [(w.get("last_error_at"), name, w.get("last_error")) for name, w in workers.items() if w.get("last_error")]
    errors.sort(reverse=True, key=lambda x: x[0] or "")
    return {
        "version": __version__,
        "environment": s.environment,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "components": {
            "frontend": {"status": "UP", "note": "You are viewing it"},
            "backend": {"status": "UP", "version": __version__},
            "database": {"status": "UP" if db_ok else "DOWN", "engine": "SQLite", "error": db_err},
            "elasticsearch": {**es_status(es, scope.is_super), "url_configured": bool(s.es_url)},
            "heartbeat_worker": workers["heartbeat"],
            "discovery_worker": workers["discovery"],
            "maintenance_worker": workers["maintenance"],
        },
        "last_successful_polling_cycle": _iso(last_poll),
        "last_discovery": ser.scan_run(last_disc) if last_disc else None,
        "last_error": {"at": errors[0][0], "component": errors[0][1], "message": errors[0][2]} if errors else None,
        "open_platform_alerts": [ser.alert(a) for a in open_platform],
    }


@router.get("/system/status")
def system_status(scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    s = get_settings()
    return {
        "version": __version__,
        "environment": s.environment,
        "timezone": s.app_timezone,
        "workers": worker_rows(db),
        "elasticsearch_url_configured": bool(s.es_url),
    }
