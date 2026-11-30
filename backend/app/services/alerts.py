"""Incident history with deduplication (no email or notifications in phase 1).

A partial unique index (status='OPEN', dedup_key) guarantees at most one open incident
per failure condition even if two processes race.
"""
from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.base import utcnow
from app.models import Alert, Application, Broker
from app.models.enums import AlertSeverity, AlertStatus, AlertType

logger = logging.getLogger(__name__)


def find_open(db: Session, dedup_key: str) -> Alert | None:
    return (
        db.query(Alert)
        .filter(Alert.dedup_key == dedup_key, Alert.status == AlertStatus.OPEN)
        .one_or_none()
    )


def fmt_local(dt: datetime | None, tz: str | None = None) -> str:
    if dt is None:
        return "never"
    zone = ZoneInfo(tz or get_settings().app_timezone)
    return dt.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S %Z")


def fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return "n/a"
    seconds = int(max(seconds, 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}m {s}s" if h else (f"{m}m {s}s" if m else f"{s}s")


def open_alert(
    db: Session,
    *,
    dedup_key: str,
    alert_type: AlertType,
    severity: AlertSeverity,
    title: str,
    description: str,
    broker: Broker | None = None,
    application: Application | None = None,
    source_host: str | None = None,
    details: dict | None = None,
    now: datetime | None = None,
) -> tuple[Alert, bool]:
    """Open an incident unless one is already open for dedup_key. Returns (alert, created)."""
    existing = find_open(db, dedup_key)
    if existing is not None:
        existing.last_updated_at = now or utcnow()
        return existing, False
    now = now or utcnow()
    alert = Alert(
        dedup_key=dedup_key,
        alert_type=alert_type,
        severity=severity,
        status=AlertStatus.OPEN,
        broker_id=broker.id if broker else None,
        application_id=application.id if application else None,
        source_host=source_host,
        title=title,
        description=description,
        triggered_at=now,
        last_updated_at=now,
        details=details or {},
    )
    try:
        with db.begin_nested():
            db.add(alert)
            db.flush()
    except IntegrityError:
        existing = find_open(db, dedup_key)
        if existing is None:
            raise
        return existing, False
    return alert, True


def resolve_alert(db: Session, alert: Alert, now: datetime | None = None, note: str | None = None) -> Alert:
    now = now or utcnow()
    alert.status = AlertStatus.RESOLVED
    alert.resolved_at = now
    alert.last_updated_at = now
    if note:
        alert.details = {**(alert.details or {}), "resolution_note": note}
    return alert


def resolve_by_key(db: Session, dedup_key: str, now: datetime | None = None, note: str | None = None) -> Alert | None:
    alert = find_open(db, dedup_key)
    if alert is not None:
        resolve_alert(db, alert, now, note)
    return alert


def record_resolved_event(
    db: Session,
    *,
    dedup_key: str,
    alert_type: AlertType,
    severity: AlertSeverity,
    title: str,
    description: str,
    broker: Broker | None = None,
    application: Application | None = None,
    source_host: str | None = None,
    related: Alert | None = None,
    details: dict | None = None,
    started_at: datetime | None = None,
    now: datetime | None = None,
) -> Alert:
    """Create an already-resolved informational record (e.g. recovery)."""
    now = now or utcnow()
    alert = Alert(
        dedup_key=dedup_key,
        alert_type=alert_type,
        severity=severity,
        status=AlertStatus.RESOLVED,
        broker_id=broker.id if broker else None,
        application_id=application.id if application else None,
        source_host=source_host,
        title=title,
        description=description,
        triggered_at=started_at or now,
        last_updated_at=now,
        resolved_at=now,
        related_alert_id=related.id if related else None,
        details=details or {},
    )
    db.add(alert)
    db.flush()
    return alert
