"""Pure heartbeat status evaluation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.models.enums import AppStatus


@dataclass(frozen=True)
class StatusDecision:
    status: AppStatus
    reason: str


def evaluate_status(
    *,
    approved: bool,
    enabled: bool,
    last_heartbeat: datetime | None,
    now: datetime,
    timeout_seconds: int,
    in_schedule: bool,
    window_start: datetime | None,
    previous: AppStatus | None,
    never_seen_is_down: bool = False,
) -> StatusDecision:
    """Freshness is always measured from the Elasticsearch *event* timestamp."""
    if not approved:
        return StatusDecision(AppStatus.PENDING_APPROVAL, "Application awaiting approval")
    if not enabled:
        return StatusDecision(AppStatus.DISABLED, "Monitoring disabled")
    if last_heartbeat is None:
        if never_seen_is_down and in_schedule:
            # every application of a broker is monitored; one that never logs the heartbeat is DOWN
            return StatusDecision(AppStatus.UNHEALTHY, "No HeartBeat : OK received from this application")
        return StatusDecision(AppStatus.UNKNOWN, "No valid heartbeat has been received yet")
    age = (now - last_heartbeat).total_seconds()
    if age <= timeout_seconds:
        return StatusDecision(AppStatus.HEALTHY, f"Last heartbeat {int(max(age, 0))}s ago (timeout {timeout_seconds}s)")
    if not in_schedule:
        if previous == AppStatus.UNHEALTHY:
            return StatusDecision(AppStatus.UNHEALTHY, "Outside monitoring schedule; open incident retained")
        return StatusDecision(AppStatus.UNKNOWN, "Outside monitoring schedule; heartbeat not expected")
    if window_start is not None and (now - window_start).total_seconds() < timeout_seconds:
        if previous == AppStatus.UNHEALTHY:
            return StatusDecision(AppStatus.UNHEALTHY, "Schedule window started; incident still open")
        return StatusDecision(AppStatus.UNKNOWN, "Schedule window just started; awaiting first heartbeat")
    return StatusDecision(
        AppStatus.UNHEALTHY, f"No heartbeat for {int(age)}s (timeout {timeout_seconds}s)"
    )
