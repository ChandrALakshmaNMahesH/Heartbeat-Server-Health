"""Monitoring schedule windows (e.g. market hours), timezone-aware, overnight-capable."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.models import MonitoringSchedule


def window_status(schedule: MonitoringSchedule | None, now_utc: datetime) -> tuple[bool, datetime | None]:
    """Return (inside schedule?, start of the current window in UTC or None for 24x7)."""
    if schedule is None or not schedule.enabled or schedule.is_24x7:
        return True, None
    tz = ZoneInfo(schedule.timezone or "Asia/Kolkata")
    local = now_utc.astimezone(tz)
    days = set(schedule.days_of_week or [])
    start: time = schedule.start_time or time(0, 0)
    end: time = schedule.end_time or time(23, 59, 59, 999999)
    today = local.date()
    t = local.timetz().replace(tzinfo=None)

    def at(d, tm) -> datetime:
        return datetime.combine(d, tm, tzinfo=tz)

    if start <= end:
        if local.weekday() in days and start <= t < end:
            return True, at(today, start).astimezone(now_utc.tzinfo)
        if local.weekday() in days and schedule.end_time is None and t >= start:
            return True, at(today, start).astimezone(now_utc.tzinfo)
        return False, None
    # Overnight window, e.g. 21:00 -> 06:00
    if local.weekday() in days and t >= start:
        return True, at(today, start).astimezone(now_utc.tzinfo)
    yesterday = today - timedelta(days=1)
    if yesterday.weekday() in days and t < end:
        return True, at(yesterday, start).astimezone(now_utc.tzinfo)
    return False, None
