from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, client_ip, get_db, require_perm
from app.core.config import get_settings
from app.core.errors import BadRequest, Conflict, NotFound, ServiceUnavailable
from app.core.permissions import P_READ, P_SCHEDULE_WRITE, P_SETTINGS_MANAGE
from app.models import Application, Broker, MonitoringSchedule
from app.schemas import serializers as ser
from app.schemas.common import ScheduleIn, SettingUpdate
from app.services.audit import audit
from app.services.settings_service import EDITABLE_KEYS, all_settings, set_setting, validate_setting

router = APIRouter(tags=["Settings & Schedules"])


@router.get("/settings")
def list_settings(scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)), db: Session = Depends(get_db)):
    s = get_settings()
    return {
        "settings": [{"key": r.key, "value": r.value, "description": r.description, "updated_by": r.updated_by,
                      "updated_at": r.updated_at.isoformat() if r.updated_at else None} for r in all_settings(db)],
        "environment": {  # read-only, secrets never returned
            "es_url_configured": bool(s.es_url), "es_auth": "api_key" if s.es_api_key else ("basic" if s.es_username else "none"),
            "es_verify_certs": s.es_verify_certs, "es_timeout_seconds": s.es_timeout_seconds,
            "es_default_timestamp_field": s.es_default_timestamp_field, "es_field_overrides": s.field_overrides,
            "app_timezone": s.app_timezone, "database": "SQLite",
            "jwt_expire_minutes": s.jwt_expire_minutes,
        },
    }


@router.put("/settings/{key}")
def update_setting(key: str, body: SettingUpdate, request: Request,
                   scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)), db: Session = Depends(get_db)):
    if key not in EDITABLE_KEYS:
        raise NotFound("Setting")
    try:
        value = validate_setting(key, body.value)
    except Exception as exc:  # noqa: BLE001
        raise BadRequest(f"Invalid value for {key}: {exc}") from exc
    row = set_setting(db, key, value, scope.user.username)
    audit(db, scope.user, "settings.update", "system_setting", key, {"value": value}, client_ip(request))
    return {"key": row.key, "value": row.value, "description": row.description, "updated_by": row.updated_by}




# ---------------------------------------------------------------- schedules
@router.get("/schedules")
def list_schedules(scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    return {"items": [ser.schedule(s) for s in db.query(MonitoringSchedule).order_by(MonitoringSchedule.name).all()]}


def _check(body: ScheduleIn) -> None:
    if not body.is_24x7 and (body.start_time is None or body.end_time is None):
        raise BadRequest("start_time and end_time are required unless the schedule is 24x7")
    if not body.is_24x7 and body.start_time == body.end_time:
        raise BadRequest("start_time and end_time must differ")


@router.post("/schedules", status_code=201)
def create_schedule(body: ScheduleIn, request: Request, scope: AccessScope = Depends(require_perm(P_SCHEDULE_WRITE)),
                    db: Session = Depends(get_db)):
    _check(body)
    if db.query(MonitoringSchedule).filter(MonitoringSchedule.name == body.name).first():
        raise Conflict("A schedule with this name exists")
    s = MonitoringSchedule(**body.model_dump())
    db.add(s)
    db.flush()
    audit(db, scope.user, "schedule.create", "monitoring_schedule", s.id, body.model_dump(mode="json"),
          client_ip(request))
    return ser.schedule(s)


@router.put("/schedules/{schedule_id}")
def update_schedule(schedule_id: int, body: ScheduleIn, request: Request,
                    scope: AccessScope = Depends(require_perm(P_SCHEDULE_WRITE)), db: Session = Depends(get_db)):
    _check(body)
    s = db.get(MonitoringSchedule, schedule_id)
    if s is None:
        raise NotFound("Schedule")
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    db.flush()
    audit(db, scope.user, "schedule.update", "monitoring_schedule", s.id, body.model_dump(mode="json"),
          client_ip(request))
    return ser.schedule(s)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: int, request: Request, scope: AccessScope = Depends(require_perm(P_SCHEDULE_WRITE)),
                    db: Session = Depends(get_db)):
    s = db.get(MonitoringSchedule, schedule_id)
    if s is None:
        raise NotFound("Schedule")
    in_use = db.query(Broker).filter(Broker.schedule_id == s.id).count() + db.query(Application).filter(
        Application.schedule_id == s.id).count()
    if in_use:
        raise Conflict(f"Schedule is used by {in_use} broker(s)/application(s)")
    audit(db, scope.user, "schedule.delete", "monitoring_schedule", s.id, {"name": s.name}, client_ip(request))
    db.delete(s)
    return {"message": "Schedule deleted"}
