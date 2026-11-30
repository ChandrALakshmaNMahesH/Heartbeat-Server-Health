"""Availability computed from persisted STATUS_CHANGE events (no fabricated data).

availability % = healthy time / (healthy + unhealthy time). UNKNOWN, DISABLED and
PENDING_APPROVAL periods are excluded from the denominator and reported separately.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Alert, HeartbeatEvent
from app.models.enums import AlertType, AppStatus, HeartbeatEventType


def status_segments(db: Session, app_id: int, start: datetime, end: datetime) -> list[dict]:
    before = (
        db.query(HeartbeatEvent)
        .filter(HeartbeatEvent.application_id == app_id,
                HeartbeatEvent.event_type == HeartbeatEventType.STATUS_CHANGE,
                HeartbeatEvent.event_ts < start)
        .order_by(HeartbeatEvent.event_ts.desc(), HeartbeatEvent.id.desc())
        .first()
    )
    events = (
        db.query(HeartbeatEvent)
        .filter(HeartbeatEvent.application_id == app_id,
                HeartbeatEvent.event_type == HeartbeatEventType.STATUS_CHANGE,
                HeartbeatEvent.event_ts >= start, HeartbeatEvent.event_ts < end)
        .order_by(HeartbeatEvent.event_ts.asc(), HeartbeatEvent.id.asc())
        .all()
    )
    segments: list[dict] = []
    cur_status = before.to_status if before else "NO_DATA"
    cur_start = start
    for ev in events:
        if ev.event_ts > cur_start:
            segments.append({"status": cur_status, "start": cur_start, "end": ev.event_ts})
        cur_status, cur_start = ev.to_status, ev.event_ts
    if end > cur_start:
        segments.append({"status": cur_status, "start": cur_start, "end": end})
    merged: list[dict] = []
    for seg in segments:
        if merged and merged[-1]["status"] == seg["status"]:
            merged[-1]["end"] = seg["end"]
        else:
            merged.append(dict(seg))
    for seg in merged:
        seg["duration_seconds"] = int((seg["end"] - seg["start"]).total_seconds())
    return merged


def summarize(segments: list[dict], poll_interval: int) -> dict:
    totals: dict[str, int] = defaultdict(int)
    for seg in segments:
        totals[seg["status"]] += seg["duration_seconds"]
    healthy = totals.get(AppStatus.HEALTHY, 0)
    unhealthy = totals.get(AppStatus.UNHEALTHY, 0)
    denom = healthy + unhealthy
    return {
        "healthy_seconds": healthy,
        "unhealthy_seconds": unhealthy,
        "unknown_seconds": totals.get(AppStatus.UNKNOWN, 0),
        "disabled_seconds": totals.get(AppStatus.DISABLED, 0) + totals.get(AppStatus.PENDING_APPROVAL, 0),
        "no_data_seconds": totals.get("NO_DATA", 0),
        "availability_percent": round(healthy * 100.0 / denom, 3) if denom else None,
        "downtime_seconds": unhealthy,
        "estimated_missed_heartbeats": unhealthy // max(poll_interval, 1),
    }


def compute_availability(db: Session, app_id: int, start: datetime, end: datetime, poll_interval: int) -> dict:
    now = datetime.now(timezone.utc)
    end = min(end, now)
    segments = status_segments(db, app_id, start, end) if end > start else []
    summary = summarize(segments, poll_interval)
    recoveries = (
        db.query(func.count(HeartbeatEvent.id))
        .filter(HeartbeatEvent.application_id == app_id,
                HeartbeatEvent.event_type == HeartbeatEventType.STATUS_CHANGE,
                HeartbeatEvent.from_status == AppStatus.UNHEALTHY, HeartbeatEvent.to_status == AppStatus.HEALTHY,
                HeartbeatEvent.event_ts >= start, HeartbeatEvent.event_ts < end)
        .scalar()
    )
    received = (
        db.query(func.count(HeartbeatEvent.id))
        .filter(HeartbeatEvent.application_id == app_id, HeartbeatEvent.event_type == HeartbeatEventType.HEARTBEAT,
                HeartbeatEvent.event_ts >= start, HeartbeatEvent.event_ts < end)
        .scalar()
    )
    incidents = (
        db.query(Alert)
        .filter(Alert.application_id == app_id, Alert.alert_type == AlertType.HEARTBEAT_TIMEOUT,
                Alert.triggered_at < end, (Alert.resolved_at.is_(None)) | (Alert.resolved_at >= start))
        .order_by(Alert.triggered_at.desc())
        .all()
    )
    return {
        **summary,
        "start": start,
        "end": end,
        "recoveries": recoveries,
        "heartbeats_received": received,
        "incident_count": len(incidents),
        "incidents": [
            {"id": a.id, "triggered_at": a.triggered_at, "resolved_at": a.resolved_at, "status": a.status,
             "duration_seconds": int(((a.resolved_at or end) - a.triggered_at).total_seconds())}
            for a in incidents
        ],
        "segments": segments,
    }


def daily_trend(db: Session, app_ids: list[int], days: int, tz: str) -> list[dict]:
    zone = ZoneInfo(tz)
    now = datetime.now(timezone.utc)
    today_local = now.astimezone(zone).date()
    out = []
    for i in range(days - 1, -1, -1):
        d = today_local - timedelta(days=i)
        start = datetime.combine(d, datetime.min.time(), tzinfo=zone).astimezone(timezone.utc)
        end = min(start + timedelta(days=1), now)
        healthy = unhealthy = 0
        for app_id in app_ids:
            s = summarize(status_segments(db, app_id, start, end), 10)
            healthy += s["healthy_seconds"]
            unhealthy += s["unhealthy_seconds"]
        denom = healthy + unhealthy
        out.append({"date": d.isoformat(), "availability_percent": round(healthy * 100 / denom, 3) if denom else None,
                    "unhealthy_seconds": unhealthy})
    return out
