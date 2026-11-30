"""Heartbeat MISSING / RESTORED emails, sent by the platform itself (replaces the separate notifier).

Same rules as the existing /opt/heartbeat-notifier/notifier.py:
* an application must stay DOWN for `heartbeat_mail.grace_seconds` (30) before the MISSING email;
* RESTORED is sent when it is healthy again, with how long it was down;
* nothing is sent outside `notify.hours` (08:30-18:30) or the application's monitoring hours, or when the platform itself has not
  polled for 3 minutes (so an Elasticsearch or platform outage does not send a flood of emails);
* applications seen for the first time are only remembered, never alerted on old outages.

On/off: `heartbeat_mail.enabled` (all), `notify.off` (per broker: "heartbeat") and
`heartbeat_mail.apps_off` (per application id). While switched off the state is still followed,
so switching on later never sends emails about old outages, and a RESTORED email is only sent
when a MISSING email was sent for that outage.

State is kept in the worker_status row "hbmail-state" (no extra table).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Application, Broker, HeartbeatState, WorkerStatus
from app.services import email_templates as tpl
from app.services.notify import deliver, recipients_for, switched_off, within_hours
from app.services.settings_service import get_setting

logger = logging.getLogger("heartbeat-mail")
STATE_ROW = "hbmail-state"
STALE_POLL_SECONDS = 180
DOWN = {"UNHEALTHY", "DOWN", "MISSING", "NOT_OK", "FAILED", "CRITICAL"}
UP = {"HEALTHY", "UP", "OK"}


def _ts(v: datetime | None) -> datetime | None:
    if v is None:
        return None
    return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def _parse(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


def _state_row(db: Session) -> WorkerStatus:
    row = db.get(WorkerStatus, STATE_ROW)
    if row is None:
        row = WorkerStatus(name=STATE_ROW, status="RUNNING", details={"apps": {}})
        db.add(row)
    return row


def cycle(db: Session, now: datetime) -> dict:
    enabled = bool(get_setting(db, "heartbeat_mail.enabled"))
    grace = int(get_setting(db, "heartbeat_mail.grace_seconds") or 30)
    apps_off = {str(x) for x in (get_setting(db, "heartbeat_mail.apps_off") or [])}
    tz = get_settings().app_timezone
    row = _state_row(db)
    known: dict = dict((row.details or {}).get("apps") or {})
    rows = (db.query(Application, Broker, HeartbeatState)
            .join(HeartbeatState, HeartbeatState.application_id == Application.id)
            .outerjoin(Broker, Broker.id == Application.broker_id)
            .filter(Application.enabled.is_(True)).all())
    sent = 0
    seen = set()
    hours_ok = within_hours(db, now)
    for app, broker, st in rows:
        if broker is not None and not broker.enabled:
            continue
        key = str(app.id)
        seen.add(key)
        status = (st.status or "").upper()
        changed = _ts(st.last_status_change_at) or now
        polled = _ts(st.last_successful_poll_at)
        mem = known.get(key)
        if mem is None:                                   # first time: remember quietly
            known[key] = {"sent": "DOWN" if status in DOWN else "UP",
                          "down_since": _iso(changed) if status in DOWN else None, "mailed": False}
            continue
        if not hours_ok or not st.in_schedule or polled is None or (now - polled).total_seconds() > STALE_POLL_SECONDS:
            continue                                      # outside monitoring hours, or the platform is not polling
        code = broker.code if broker else None
        name = broker.name if broker else "Unknown broker"
        down_for = (now - changed).total_seconds()
        info = dict(broker=name, app=app.name, last_hb=_ts(st.last_heartbeat_at), timeout=int(
            app.timeout_seconds or (broker.timeout_seconds if broker else None) or 30), index=app.index_pattern,
            host=st.last_heartbeat_host, message=app.expected_heartbeat_message or (
                broker.default_heartbeat_message if broker else None) or "HeartBeat : OK", now=now, tz=tz)
        if status in DOWN and mem["sent"] != "DOWN" and down_for >= grace:
            mailed = False
            retry = _parse(mem.get("retry_at"))
            if enabled and retry and now < retry:
                continue                                  # the last MISSING email could not be delivered; wait
            if enabled:
                off = switched_off(db, "heartbeat", code) or key in apps_off
                subject, html, text = tpl.heartbeat_email(down=True, down_for=down_for, **info)
                n = deliver(db, kind="HEARTBEAT", severity="DOWN", subject=subject, html=html, text=text,
                            recipients=recipients_for(db, "heartbeat", code), broker_code=code,
                            audience="BROKER" if code else "ADMIN",
                            details={"application_id": app.id, "event": "DOWN"}, switched_off=off)
                mailed = n.status == "SENT"
                sent += 1
                if n.status not in ("SENT", "SWITCHED_OFF"):  # no recipients / mail failed: try again in 10 min
                    known[key] = {**mem, "retry_at": _iso(now + timedelta(minutes=10))}
                    continue
            known[key] = {"sent": "DOWN", "down_since": _iso(changed), "mailed": mailed}
        elif status in UP and mem["sent"] == "DOWN":
            start = _parse(mem.get("down_since")) or changed
            if enabled and mem.get("mailed"):
                off = switched_off(db, "heartbeat", code) or key in apps_off
                subject, html, text = tpl.heartbeat_email(down=False, down_for=(changed - start).total_seconds(), **info)
                deliver(db, kind="HEARTBEAT", severity="RECOVERED", subject=subject, html=html, text=text,
                        recipients=recipients_for(db, "heartbeat", code), broker_code=code,
                        audience="BROKER" if code else "ADMIN",
                        details={"application_id": app.id, "event": "RECOVERED"}, switched_off=off)
                sent += 1
            known[key] = {"sent": "UP", "down_since": None, "mailed": False}
    for key in list(known):                              # deleted or disabled applications
        if key not in seen:
            del known[key]
    row.details = {"apps": known, "updated_at": now.isoformat()}
    row.last_heartbeat_at = now
    db.flush()
    return {"enabled": enabled, "applications": len(seen), "emails": sent}
