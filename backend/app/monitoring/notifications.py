"""Scheduled Server Health reports and resource usage alerts.

Reports: at each time in `reports.times` (default 08:30 and 17:30, platform time zone) every broker
that has servers or applications gets a report for its own servers and applications, and the
administrators get one combined report. A report slot is sent once; after a restart a slot is
still sent if it is less than 2 hours late.

Alerts: every minute each server's CPU, memory, page file, cache memory and every drive is compared
with `alerts.warning_pct` (75 %) and `alerts.critical_pct` (90 %). An alert is sent only after the
value has stayed above the threshold for `alerts.sustain_minutes` (5); a higher level is sent at
once when it is reached; while it stays high a reminder goes out every `alerts.repeat_hours` (4);
when it falls 5 points below the warning threshold a "back to normal" message is sent.
A server that stops reporting to Prometheus is alerted the same way (`alerts.server_down`).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.integrations.prometheus.client import PromGateway
from app.models import Broker, Notification, ResourceAlertState
from app.monitoring import server_health as sh
from app.services import email_templates as tpl
from app.services.live import build_snapshot
from app.services.notify import deliver, recipients_for, switched_off, within_hours
from app.services.settings_service import get_setting

logger = logging.getLogger("notifications")
HYSTERESIS = 5.0          # percentage points below the warning threshold before "back to normal"
LATE_GRACE = timedelta(hours=2)
RANK = {"OK": 0, "WARNING": 1, "CRITICAL": 2}


def _tz() -> str:
    return get_settings().app_timezone


# ------------------------------------------------------------------- reports
def due_report_slots(db: Session, now: datetime) -> list[str]:
    """Report slots (e.g. '2026-11-26 08:30') that are due now and not sent yet."""
    if not get_setting(db, "reports.enabled"):
        return []
    tz = ZoneInfo(_tz())
    local = now.astimezone(tz)
    out = []
    for hhmm in str(get_setting(db, "reports.times") or "").split(","):
        hhmm = hhmm.strip()
        if not hhmm:
            continue
        h, m = (int(x) for x in hhmm.split(":"))
        slot_time = local.replace(hour=h, minute=m, second=0, microsecond=0)
        if not (slot_time <= local < slot_time + LATE_GRACE):
            continue
        slot = slot_time.strftime("%Y-%m-%d %H:%M")
        sent = db.query(Notification.id).filter(Notification.kind == "REPORT").filter(
            Notification.details["slot"].as_string() == slot).first()
        if not sent:
            out.append(slot)
    return out


def _slot_label(slot: str) -> str:
    h = int(slot[11:13])
    return "Morning" if h < 12 else "Afternoon" if h < 16 else "Evening"


def send_reports(db: Session, prom: PromGateway | None, now: datetime, slot: str | None = None,
                 only: str | None = None) -> list[Notification]:
    """Build and send one report per broker plus the combined administrator report.

    only='ADMIN' or a broker code limits it (used by "Send now" in the platform)."""
    tz = _tz()
    slot = slot or now.astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")
    label = _slot_label(slot) if only is None else "On request"
    warn = float(get_setting(db, "alerts.warning_pct") or 75)
    crit = float(get_setting(db, "alerts.critical_pct") or 90)
    servers: list[dict] = []
    prom_error = None
    if prom is not None:
        try:
            servers = sh.overview_health(db, prom, None, "1h")["servers"]
        except Exception as exc:  # noqa: BLE001 - a Prometheus outage must not stop the heartbeat part
            prom_error = str(exc)[:200]
    brokers = {b.code.upper(): b for b in db.query(Broker).all()}
    for s in servers:
        b = brokers.get((s.get("broker_code") or "").upper())
        s["broker_name"] = b.name if b else None
        s.pop("series", None)
    snap = build_snapshot(db, None)
    hb = []
    for b in snap["brokers"]:
        down_apps = sorted(a["name"] for a in snap["applications"] if a["broker_id"] == b["id"] and a["status"] == "DOWN")
        hb.append({"code": b["code"], "name": b["name"], "total": b["total"], "up": b.get("up", 0),
                   "down": b.get("down", 0), "down_apps": down_apps})
    open_by_broker: dict[str | None, int] = {}
    for st in db.query(ResourceAlertState).filter(ResourceAlertState.active_level.isnot(None)).all():
        open_by_broker[st.broker_code] = open_by_broker.get(st.broker_code, 0) + 1
    out = []
    details = {"slot": slot, "prometheus_error": prom_error} if prom_error else {"slot": slot}
    if only in (None, "ADMIN"):
        subject, html, text = tpl.report_email(label=label, audience_name="All brokers", now=now, tz=tz, servers=servers,
                                               brokers=hb, warn=warn, crit=crit, open_alerts=sum(open_by_broker.values()))
        out.append(deliver(db, kind="REPORT", subject=subject, html=html, text=text, recipients=recipients_for(db, "reports", None, "combined"),
                           audience="ADMIN", details=details))
    for b in hb:
        if only not in (None, b["code"]):
            continue
        mine = [s for s in servers if (s.get("broker_code") or "").upper() == b["code"].upper()]
        if not mine and not b["total"]:
            continue
        subject, html, text = tpl.report_email(label=label, audience_name=b["name"], now=now, tz=tz, servers=mine,
                                               brokers=[b], warn=warn, crit=crit,
                                               open_alerts=open_by_broker.get(b["code"].upper(), 0))
        out.append(deliver(db, kind="REPORT", subject=subject, html=html, text=text,
                           recipients=recipients_for(db, "reports", b["code"], "broker"), broker_code=b["code"], audience="BROKER",
                           details=details, switched_off=switched_off(db, "reports", b["code"])))
    return out


# -------------------------------------------------------------------- alerts
def _watched(s: dict) -> list[tuple[str, str | None, float | None]]:
    """(metric, item, value %) for one server."""
    mem = s.get("memory") or {}
    cache_pct = None
    if mem.get("cached_bytes") is not None and mem.get("total_bytes"):
        cache_pct = round(100 * mem["cached_bytes"] / mem["total_bytes"], 1)
    out = [("cpu", None, s.get("cpu_pct")), ("memory", None, mem.get("used_pct")),
           ("pagefile", None, (s.get("swap") or {}).get("used_pct")), ("cache", None, cache_pct)]
    out += [("disk", d["name"], d.get("used_pct")) for d in s.get("disks", [])]
    return out


DELIVERED = ("SENT", "SWITCHED_OFF")
RETRY = timedelta(minutes=10)          # an alert email that could not be delivered is tried again after this
_retry_at: dict[str, datetime] = {}
_checked: set[str] = set()


def _was_delivered(db: Session, st: ResourceAlertState) -> bool:
    """Did any email for this open alert actually go out? (Alerts opened while mail had no recipients or failed
    must not stay silent until the 4-hour reminder.)"""
    from app.models import Notification
    q = db.query(Notification).filter(Notification.kind == "ALERT", Notification.status.in_(DELIVERED))
    if st.fired_at:
        q = q.filter(Notification.created_at >= st.fired_at - timedelta(minutes=2))
    return any((n.details or {}).get("key") == st.key for n in q.order_by(Notification.id.desc()).limit(500))


def evaluate_alerts(db: Session, prom: PromGateway, now: datetime) -> dict:
    if not get_setting(db, "alerts.enabled"):
        return {"enabled": False}
    warn = float(get_setting(db, "alerts.warning_pct") or 75)
    crit = max(warn, float(get_setting(db, "alerts.critical_pct") or 90))
    sustain = timedelta(minutes=int(get_setting(db, "alerts.sustain_minutes") or 5))
    repeat = timedelta(hours=int(get_setting(db, "alerts.repeat_hours") or 4))
    if not within_hours(db, now):
        return {"enabled": True, "outside_hours": True}      # state is kept; checked again inside the hours
    watch_down = bool(get_setting(db, "alerts.server_down"))
    servers = sh.overview_health(db, prom, None, "1h")["servers"]
    brokers = {b.code.upper(): b.name for b in db.query(Broker).all()}
    states = {st.key: st for st in db.query(ResourceAlertState).all()}
    seen, sent = set(), 0
    for s in servers:
        code = (s.get("broker_code") or "").upper() or None
        items = [] if not s.get("up") else _watched(s)
        if watch_down:
            items.append(("status", None, None))
        for metric, item, value in items:
            if metric != "status" and value is None:
                continue
            key = f"{s['id']}|{metric}|{item or ''}"[:160]
            seen.add(key)
            st = states.get(key)
            if st is None:
                st = ResourceAlertState(key=key, server_id=s["id"], server_name=s["name"], metric=metric, item=item,
                                        level="OK", updated_at=now)
                db.add(st)
                states[key] = st
            st.server_name, st.broker_code, st.updated_at = s["name"], code, now
            if metric == "status":
                level = "OK" if s.get("up") else "CRITICAL"
                st.value = None
            else:
                st.value = value
                level = "CRITICAL" if value >= crit else "WARNING" if value >= warn else "OK"
            st.level = level
            ctx = dict(server=s["name"], host_name=s.get("host_name"), broker=brokers.get(code or ""),
                       metric=metric, item=item, now=now, tz=_tz())
            if level != "OK" and st.active_level is not None and key not in _checked:
                _checked.add(key)
                if not _was_delivered(db, st):          # opened earlier but never emailed: send it now
                    st.active_level = st.last_notified_at = st.fired_at = None
            if level != "OK":
                st.above_since = st.above_since or now
                st.peak = max(st.peak or 0, value or 0) if metric != "status" else None
                threshold = crit if level == "CRITICAL" else warn
                held = now - st.above_since >= sustain
                if st.active_level is None and held:
                    if _retry_at.get(key) and now < _retry_at[key]:
                        continue                                         # last attempt failed; wait a little
                    reminder = False
                elif st.active_level is not None and RANK[level] > RANK[st.active_level]:
                    reminder = False                                     # escalation: send at once
                elif st.active_level is not None and st.last_notified_at and now - st.last_notified_at >= repeat:
                    reminder = True
                else:
                    continue
                subject, html, text = tpl.alert_email(level=level, value=value, threshold=threshold,
                                                      above_since=st.above_since, peak=st.peak, reminder=reminder,
                                                      extra=_extra(s, metric), **ctx)
                n = _send_pair(db, code, "ALERT", level, subject, html, text, {"key": key, "value": value, "level": level})
                if n.status not in DELIVERED and not reminder:
                    _retry_at[key] = now + RETRY                         # not delivered: try again later
                    sent += 1
                    continue
                _retry_at.pop(key, None)
                st.active_level, st.last_notified_at = level, now
                st.fired_at = st.fired_at if reminder or st.fired_at else now
                sent += 1
            else:
                recovered = metric == "status" or value < warn - HYSTERESIS
                if st.active_level is not None and recovered:
                    subject, html, text = tpl.resolved_email(value=value, threshold=warn, fired_at=st.fired_at,
                                                             peak=st.peak, **ctx)
                    _send_pair(db, code, "RESOLVED", None, subject, html, text, {"key": key, "value": value})
                    sent += 1
                    st.active_level = st.fired_at = st.last_notified_at = st.peak = None
                    st.above_since = None
                elif st.active_level is None:
                    st.above_since = None
                    st.peak = None
    for key, st in states.items():          # a drive or server that disappeared: forget quietly
        if key not in seen and st.active_level is None:
            db.delete(st)
    db.flush()
    return {"servers": len(servers), "notifications": sent,
            "open": sum(1 for st in states.values() if st.active_level)}


def _extra(s: dict, metric: str) -> list[tuple[str, str]]:
    mem = s.get("memory") or {}
    if metric == "memory":
        return [("Memory", f"{tpl.fmt_bytes(mem.get('used_bytes'))} used of {tpl.fmt_bytes(mem.get('total_bytes'))} "
                           f"({tpl.fmt_bytes(mem.get('available_bytes'))} available)")]
    if metric == "pagefile":
        sw = s.get("swap") or {}
        return [("Page file", f"{tpl.fmt_bytes(sw.get('used_bytes'))} used of {tpl.fmt_bytes(sw.get('total_bytes'))}")]
    if metric == "cpu":
        return [("Processor queue / load", str(s.get("queue") if s.get("queue") is not None else "—"))]
    return []


def _send_pair(db: Session, code: str | None, kind: str, severity: str | None, subject: str, html: str, text: str,
               details: dict):
    """Broker contacts and administrators get the message (each address once)."""
    to = recipients_for(db, "alerts", code)
    return deliver(db, kind=kind, severity=severity, subject=subject, html=html, text=text, recipients=to,
            broker_code=code, audience="BROKER" if code else "ADMIN", details=details,
            switched_off=switched_off(db, "alerts", code))
