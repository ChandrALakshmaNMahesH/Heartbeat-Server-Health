"""Reports & alerts: history, mail check, recipients, send a report now, open resource alerts."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, client_ip, get_db, require_perm
from app.api.v1.server_health import get_prom
from app.core.config import get_settings
from app.core.errors import BadRequest, NotFound
from app.core.permissions import P_READ, P_SETTINGS_MANAGE
from app.integrations.prometheus.client import PromGateway
from app.models import Broker, Notification, ResourceAlertState
from app.monitoring.notifications import send_reports
from app.services import email_templates as tpl
from app.services.audit import audit
from app.services.notify import admin_recipients, deliver, mail_status
from app.services.settings_service import get_setting

router = APIRouter(tags=["Reports & alerts"])


def _visible_codes(db: Session, scope: AccessScope) -> set[str] | None:
    """None = everything (administrators)."""
    if scope.can(P_SETTINGS_MANAGE):
        return None
    return {b.code.upper() for b in db.query(Broker).all() if scope.can_see_broker(b.id)}


def _row(n: Notification, body: bool = False) -> dict:
    out = {"id": n.id, "kind": n.kind, "severity": n.severity, "broker_code": n.broker_code, "audience": n.audience,
           "subject": n.subject, "recipients": n.recipients, "status": n.status, "error": n.error,
           "created_at": n.created_at.isoformat(), "sent_at": n.sent_at.isoformat() if n.sent_at else None}
    if body:
        from app.services.brand import inline_for_preview
        out["body_html"] = inline_for_preview(n.body_html or "")
    return out


@router.get("/notifications", summary="Reports and alerts produced by the platform, newest first")
def list_notifications(kind: str | None = None, broker: str | None = None, page: int = Query(1, ge=1),
                       page_size: int = Query(50, ge=1, le=200), scope: AccessScope = Depends(require_perm(P_READ)),
                       db: Session = Depends(get_db)):
    q = db.query(Notification)
    codes = _visible_codes(db, scope)
    if codes is not None:
        q = q.filter(Notification.audience == "BROKER", Notification.broker_code.in_(codes or {"-"}))
    if kind:
        q = q.filter(Notification.kind == kind.upper())
    if broker:
        q = q.filter(Notification.broker_code == broker.upper())
    total = q.count()
    rows = q.order_by(Notification.created_at.desc(), Notification.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "items": [_row(n) for n in rows]}


@router.get("/notifications/{nid}", summary="One report or alert, with the email as sent")
def get_notification(nid: int, scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    n = db.get(Notification, nid)
    codes = _visible_codes(db, scope)
    if n is None or (codes is not None and (n.audience != "BROKER" or (n.broker_code or "").upper() not in codes)):
        raise NotFound("Notification")
    return _row(n, body=True)


@router.get("/resource-alerts", summary="Resources above the threshold right now (open alerts)")
def open_resource_alerts(scope: AccessScope = Depends(require_perm(P_READ)), db: Session = Depends(get_db)):
    codes = _visible_codes(db, scope)
    rows = db.query(ResourceAlertState).filter(ResourceAlertState.active_level.isnot(None)).all()
    return {"items": [{"server": r.server_name, "broker_code": r.broker_code, "metric": r.metric, "item": r.item,
                       "value": r.value, "level": r.active_level, "since": r.fired_at.isoformat() if r.fired_at else None,
                       "peak": r.peak} for r in rows if codes is None or (r.broker_code or "").upper() in codes]}


@router.get("/notify/config", summary="Mail status, recipients and report/alert settings (admins)")
def notify_config(scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)), db: Session = Depends(get_db)):
    keys = ["notify.admin_emails", "notify.broker_emails", "reports.enabled", "reports.times", "alerts.enabled",
            "alerts.warning_pct", "alerts.critical_pct", "alerts.sustain_minutes", "alerts.repeat_hours",
            "alerts.server_down", "notify.off", "heartbeat_mail.enabled", "heartbeat_mail.grace_seconds",
            "heartbeat_mail.apps_off", "notify.hours"]
    from app.services.notify import recipient_list, rule_list
    settings = {k: get_setting(db, k) for k in keys}
    settings["notify.recipients"] = recipient_list(db)
    settings["notify.rules"] = rule_list(db)
    return {"mail": mail_status(), "settings": settings,
            "timezone": get_settings().app_timezone, "old_notifier": old_notifier_state()}


def old_notifier_state() -> str:
    """Whether the separate heartbeat-notifier service (sends the same heartbeat emails) is still running:
    active / inactive / unknown. Read-only: the platform never starts or stops it."""
    import shutil
    import subprocess

    if not shutil.which("systemctl"):
        return "unknown"
    try:
        r = subprocess.run(["systemctl", "is-active", "heartbeat-notifier"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    out = (r.stdout or "").strip()
    return "active" if out == "active" else "inactive" if out in ("inactive", "failed", "unknown") else "unknown"


class TestMailIn(BaseModel):
    to: str | None = Field(None, max_length=254)
    rule: str | None = Field(None, max_length=80)


@router.post("/notify/test", summary="Send a test email (to the given address or to the administrators)")
def notify_test(body: TestMailIn, request: Request, scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)),
                db: Session = Depends(get_db)):
    from app.services.settings_service import _email
    try:
        if body.rule:
            from app.services.notify import CC, rule_list
            r = next((x for x in rule_list(db) if x["name"] == body.rule), None)
            if r is None:
                raise BadRequest("That email alert does not exist (save it first)")
            to = list(r["to"]) + [CC + e for e in r.get("cc") or []]
        else:
            to = [_email(body.to)] if body.to else admin_recipients(db)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    now = datetime.now(timezone.utc)
    subject, html, text = tpl.test_email(mail_status()["sender"] or "(not set)", now, get_settings().app_timezone)
    n = deliver(db, kind="TEST", subject=subject, html=html, text=text, recipients=to, audience="ADMIN")
    audit(db, scope.user, "notify.test", "notification", str(n.id), {"status": n.status}, client_ip(request))
    db.commit()
    return _row(n)


class SendReportIn(BaseModel):
    target: str = Field("ADMIN", max_length=32)   # ADMIN or a broker code


@router.post("/reports/send-now", summary="Send the Server Health report now (admins)")
def report_now(body: SendReportIn, request: Request, scope: AccessScope = Depends(require_perm(P_SETTINGS_MANAGE)),
               db: Session = Depends(get_db), prom: PromGateway = Depends(get_prom)):
    target = body.target.upper()
    if target != "ADMIN" and not db.query(Broker).filter(Broker.code == target).first():
        raise NotFound("Broker")
    out = send_reports(db, prom, datetime.now(timezone.utc), only=target)
    audit(db, scope.user, "report.send_now", "report", target, {"sent": [n.status for n in out]}, client_ip(request))
    db.commit()
    return {"items": [_row(n) for n in out]}
