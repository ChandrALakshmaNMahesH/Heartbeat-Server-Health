"""Application Versions: ModernAlgos production versions and each client's versions side by side."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, client_ip, get_db, require_perm
from app.core.errors import NotFound
from app.core.permissions import P_READ, P_SETTINGS_MANAGE
from app.models import Application, AppVersion, Broker
from app.monitoring.log_scan import current_version, record_version
from app.services.audit import audit
from app.services.settings_service import get_setting

router = APIRouter(tags=["Application versions"])


def _vkey(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))


@router.get("/versions", summary="Current version of every application at ModernAlgos and at each client")
def versions_matrix(scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    ref_code = (get_setting(db, "versions.reference_broker") or "MODERNALGOS").upper()
    brokers = [b for b in db.query(Broker).order_by(Broker.name).all() if scope.can_see_broker(b.id) or b.code.upper() == ref_code]
    ref = next((b for b in brokers if b.code.upper() == ref_code), None)
    cols = ([ref] if ref else []) + [b for b in brokers if b is not ref and scope.can_see_broker(b.id)]
    names = {a.name for a in db.query(Application.name).filter(Application.broker_id.in_([b.id for b in cols])).all()}
    names |= {v.application_name for v in db.query(AppVersion.application_name).filter(AppVersion.broker_id.in_([b.id for b in cols])).distinct()}
    apps_at = {(a.broker_id, a.name) for a in db.query(Application.broker_id, Application.name).all()}
    rows = []
    for name in sorted(names, key=str.lower):
        cells = {}
        for b in cols:
            cur = current_version(db, b.id, name)
            cells[b.code] = None if cur is None else {"version": cur.version, "since": cur.first_seen_at.isoformat(),
                                                      "last_seen": cur.last_seen_at.isoformat(), "source": cur.source}
            if cur is None and (b.id, name) in apps_at:
                cells[b.code] = {"version": None, "runs": True}
        ref_v = (cells.get(ref.code) or {}).get("version") if ref else None
        for b in cols:
            c = cells.get(b.code)
            if c and c.get("version") and ref_v and b is not ref:
                c["vs_reference"] = "same" if c["version"] == ref_v else ("behind" if _vkey(c["version"]) < _vkey(ref_v) else "ahead")
        if any(c for c in cells.values()):
            rows.append({"application": name, "cells": cells})
    return {"reference": ref.code if ref else None,
            "columns": [{"code": b.code, "name": b.name, "reference": b is ref} for b in cols], "rows": rows}


@router.get("/versions/history", summary="Every version an application had at one broker")
def version_history(broker: str, application: str, scope: AccessScope = Depends(require_perm(P_READ)),
                    db: Session = Depends(get_db)):
    b = db.query(Broker).filter(Broker.code == broker.upper()).first()
    ref_code = (get_setting(db, "versions.reference_broker") or "MODERNALGOS").upper()
    if b is None or not (scope.can_see_broker(b.id) or b.code.upper() == ref_code):
        raise NotFound("Broker")
    rows = (db.query(AppVersion).filter_by(broker_id=b.id, application_name=application)
            .order_by(AppVersion.first_seen_at.desc(), AppVersion.id.desc()).all())
    return {"broker_code": b.code, "application": application, "items": [
        {"version": r.version, "source": r.source, "from": r.first_seen_at.isoformat(), "last_seen": r.last_seen_at.isoformat(),
         "recorded_by": r.recorded_by, "note": r.note, "sample": r.sample} for r in rows]}


class VersionIn(BaseModel):
    broker_code: str = Field(..., max_length=32)
    application: str = Field(..., min_length=1, max_length=255)
    version: str = Field(..., min_length=1, max_length=64, pattern=r"^\s*[vV]?\d+(\.\d+){0,3}([-+ ._]?[A-Za-z0-9]+)*\s*$")
    note: str | None = Field(None, max_length=255)


@router.post("/versions", summary="Record a deployed version by hand (admins)")
def add_version(body: VersionIn, request: Request, scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)),
                db: Session = Depends(get_db)):
    b = db.query(Broker).filter(Broker.code == body.broker_code.upper()).first()
    if b is None:
        raise NotFound("Broker")
    added = record_version(db, b, body.application.strip(), body.version.strip(), datetime.now(timezone.utc),
                           source="MANUAL", user=scope.user.username, note=(body.note or "").strip() or None)
    audit(db, scope.user, "version.record", "application", f"{b.code}/{body.application}",
          {"version": body.version, "new": added}, client_ip(request))
    db.commit()
    return {"recorded": added}
