"""Heartbeat monitoring engine.

Each cycle:
  1. Ping Elasticsearch once. If unreachable -> open ONE platform incident, record the
     error on due applications and DO NOT change any application status.
  2. For every approved, enabled application whose poll interval has elapsed, run one
     small time-bounded query for heartbeat documents (newest first).
  3. Record new heartbeat events (deduplicated on application + event timestamp),
     advance last_heartbeat monotonically (out-of-order/delayed events never move it
     backwards), evaluate status, and open/resolve incidents on transitions.
"""
from __future__ import annotations

import logging
import threading
import time as _time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.database.base import insert_ignore, utcnow
from app.integrations.elasticsearch.client import ElasticsearchQueryError, ElasticsearchUnavailable, ESGateway
from app.integrations.elasticsearch.fields import (
    FieldInfo,
    first_scalar,
    flatten_mapping_response,
    get_path,
    heartbeat_query,
    parse_es_time,
    resolve_roles,
    time_range_filter,
)
from app.models import Application, Broker, BrokerSource, HeartbeatEvent, HeartbeatState
from app.models.enums import (
    AlertSeverity,
    AlertType,
    AppStatus,
    ApprovalStatus,
    HeartbeatEventType,
)
from app.monitoring.schedule import window_status
from app.monitoring.status import evaluate_status
from app.services import alerts as alert_svc
from app.services.settings_service import get_setting

logger = logging.getLogger(__name__)

ES_DEDUP_KEY = "system:elasticsearch"
_RESOLUTION_TTL = 600


class MonitorConfigError(Exception):
    pass


@dataclass
class EffectiveConfig:
    index_pattern: str
    heartbeat_message: str
    poll_interval: int
    timeout: int
    timezone: str
    overrides: dict[str, str]
    identity_field: str | None
    identity_value: str | None


@dataclass
class CycleResult:
    es_available: bool = True
    polled: int = 0
    errors: int = 0
    transitions: list[tuple[int, str, str]] = field(default_factory=list)
    duration_ms: int = 0
    error: str | None = None


def effective_config(db: Session, app: Application, broker: Broker) -> EffectiveConfig:
    bs: BrokerSource | None = app.broker_source
    if bs is None:
        enabled_sources = [s for s in broker.sources if s.enabled]
        if app.index_pattern:
            matching = [s for s in enabled_sources if s.index_pattern == app.index_pattern]
            bs = matching[0] if len(matching) == 1 else None
        elif len(enabled_sources) == 1:
            bs = enabled_sources[0]
        elif len(enabled_sources) > 1:
            raise MonitorConfigError(
                "Broker has several source rules; set the application's index pattern or broker source"
            )
    index_pattern = app.index_pattern or (bs.index_pattern if bs else None)
    if not index_pattern:
        raise MonitorConfigError("No Elasticsearch index pattern configured for application or broker")
    default_poll = int(get_setting(db, "heartbeat.default_poll_interval_seconds") or 10)
    default_timeout = int(get_setting(db, "heartbeat.default_timeout_seconds") or 30)
    default_msg = get_setting(db, "heartbeat.default_message") or "HeartBeat : OK"
    overrides = {
        "application": app.application_field or (bs.application_field if bs else None) or "",
        "hostname": app.host_field or (bs.host_field if bs else None) or "",
        "message": app.message_field or (bs.message_field if bs else None) or "",
        "timestamp": app.timestamp_field or (bs.timestamp_field if bs else None) or "",
    }
    identity_field = identity_value = None
    if bs is not None and bs.identity_field:
        identity_field, identity_value = bs.identity_field, bs.identity_value
    return EffectiveConfig(
        index_pattern=index_pattern,
        heartbeat_message=app.expected_heartbeat_message or broker.default_heartbeat_message or default_msg,
        poll_interval=int(app.poll_interval_seconds or broker.poll_interval_seconds or default_poll),
        timeout=int(app.timeout_seconds or broker.timeout_seconds or default_timeout),
        timezone=app.timezone or broker.timezone,
        overrides={k: v for k, v in {**get_settings().field_overrides, **overrides}.items() if v},
        identity_field=identity_field,
        identity_value=identity_value,
    )


def _equals(info: FieldInfo, value: str) -> dict:
    if info.agg_field:
        return {"term": {info.agg_field: value}}
    return {"match_phrase": {info.field: value}}


class HeartbeatEngine:
    def __init__(self, session_factory: sessionmaker, es: ESGateway, clock=utcnow):
        self.session_factory = session_factory
        self.es = es
        self.clock = clock
        self._resolution_cache: dict[tuple, tuple[float, dict[str, FieldInfo | None], dict]] = {}
        self._lock = threading.Lock()

    # ----------------------------------------------------- field resolution
    def resolve(self, pattern: str, overrides: dict[str, str]) -> tuple[dict[str, FieldInfo | None], dict]:
        key = (pattern, tuple(sorted(overrides.items())))
        now = _time.monotonic()
        cached = self._resolution_cache.get(key)
        if cached and now - cached[0] < _RESOLUTION_TTL:
            return cached[1], cached[2]
        flat_by_index = flatten_mapping_response(self.es.get_mapping(pattern))
        flat_by_index = {i: f for i, f in flat_by_index.items() if not i.startswith(".") or pattern.startswith(".")}
        if not flat_by_index:
            raise MonitorConfigError(f"Index pattern '{pattern}' matches no indices")
        merged: dict[str, FieldInfo] = {}
        for flat in flat_by_index.values():
            for k, v in flat.items():
                merged.setdefault(k, v)
        resolved = resolve_roles(merged, overrides, get_settings().es_default_timestamp_field)
        self._resolution_cache[key] = (now, resolved, merged)
        return resolved, merged

    def invalidate_cache(self) -> None:
        self._resolution_cache.clear()

    # ------------------------------------------------------------ querying
    def fetch_heartbeats(
        self, app: Application, cfg: EffectiveConfig, since: datetime, until: datetime, size: int = 50
    ) -> list[tuple[datetime, str | None]]:
        resolved, merged = self.resolve(cfg.index_pattern, cfg.overrides)
        ts = resolved.get("timestamp")
        app_field = resolved.get("application")
        if ts is None:
            raise MonitorConfigError("No date timestamp field resolvable in index pattern")
        if app_field is None:
            raise MonitorConfigError("No application name field resolvable in index pattern")
        hbq = heartbeat_query(resolved, [cfg.heartbeat_message])
        if hbq is None:
            raise MonitorConfigError("No message field resolvable to match the heartbeat message")
        filters: list[dict] = [time_range_filter(ts.field, since, until), _equals(app_field, app.name), hbq]
        if cfg.identity_field:
            info = merged.get(cfg.identity_field)
            if info is None:
                raise MonitorConfigError(f"Broker identity field '{cfg.identity_field}' not present in mapping")
            filters.append(_equals(info, cfg.identity_value or ""))
        host_info = resolved.get("hostname")
        if app.host_id and app.host is not None:
            if host_info is None:
                raise MonitorConfigError("Application is pinned to a host but no host field is resolvable")
            filters.append(
                {"bool": {"should": [_equals(host_info, v) for v in sorted({
                    app.host.hostname, app.host.hostname.upper(), app.host.display_name or app.host.hostname})],
                          "minimum_should_match": 1}}
            )
        source_fields = [ts.field] + ([host_info.field] if host_info else [])
        body = {
            "size": size,
            "track_total_hits": False,
            "sort": [{ts.field: {"order": "desc"}}],
            "_source": source_fields,
            "query": {"bool": {"filter": filters}},
        }
        resp = self.es.search(cfg.index_pattern, body)
        shards = resp.get("_shards", {})
        if shards.get("total", 1) == 0:
            raise MonitorConfigError(f"Index pattern '{cfg.index_pattern}' matched no indices")
        if shards.get("failed", 0) and shards.get("successful", 0) == 0:
            raise ElasticsearchQueryError(f"All shards failed: {shards.get('failures')}")
        out: list[tuple[datetime, str | None]] = []
        for hit in resp.get("hits", {}).get("hits", []):
            src = hit.get("_source", {})
            t = parse_es_time(get_path(src, ts.field))
            if t is None and hit.get("sort"):
                t = parse_es_time(hit["sort"][0])
            if t is None:
                continue
            host = first_scalar(get_path(src, host_info.field)) if host_info else None
            out.append((t, str(host).lower() if host else None))
        return out

    # --------------------------------------------------------------- cycle
    def due_application_ids(self, db: Session, now: datetime, force: bool) -> list[int]:
        rows = (
            db.query(Application, HeartbeatState)
            .join(Broker, Broker.id == Application.broker_id)
            .outerjoin(HeartbeatState, HeartbeatState.application_id == Application.id)
            .all()
        )
        due = []
        default_poll = int(get_setting(db, "heartbeat.default_poll_interval_seconds") or 10)
        for app, state in rows:
            poll = int(app.poll_interval_seconds or app.broker.poll_interval_seconds or default_poll)
            if force or state is None or state.last_poll_at is None:
                due.append(app.id)
            elif (now - state.last_poll_at).total_seconds() >= poll - 0.5:
                due.append(app.id)
        return due

    def run_cycle(self, force: bool = False) -> CycleResult:
        started = _time.monotonic()
        result = CycleResult()
        now = self.clock()
        with self.session_factory() as db:
            due = self.due_application_ids(db, now, force)
        if not due:
            result.duration_ms = int((_time.monotonic() - started) * 1000)
            return result
        try:
            self.es.info()
            self._es_recovered(now)
        except ElasticsearchUnavailable as exc:
            result.es_available = False
            result.error = str(exc)
            self._es_down(due, str(exc), now)
            result.duration_ms = int((_time.monotonic() - started) * 1000)
            return result
        for app_id in due:
            try:
                transition = self.poll_application(app_id, now=self.clock())
                result.polled += 1
                if transition:
                    result.transitions.append(transition)
            except ElasticsearchUnavailable as exc:
                # Cluster dropped mid-cycle: stop, do not touch statuses.
                result.es_available = False
                result.error = str(exc)
                self._es_down([app_id], str(exc), self.clock())
                break
            except Exception as exc:  # noqa: BLE001
                result.errors += 1
                logger.exception("Polling application %s failed", app_id)
                self._record_error(app_id, f"Internal error: {exc}", self.clock())
        result.duration_ms = int((_time.monotonic() - started) * 1000)
        return result

    # -------------------------------------------------------------- per app
    def poll_application(self, app_id: int, now: datetime | None = None) -> tuple[int, str, str] | None:
        now = now or self.clock()
        with self.session_factory() as db:
            app = db.get(Application, app_id)
            if app is None:
                return None
            broker = app.broker
            from app.discovery.engine import ensure_state

            state = ensure_state(db, app)
            approved = app.approval_status == ApprovalStatus.APPROVED
            enabled = app.enabled and broker.enabled
            previous = AppStatus(state.status)
            state.last_poll_at = now

            if not approved or not enabled:
                decision = evaluate_status(approved=approved, enabled=enabled, last_heartbeat=state.last_heartbeat_at,
                                           now=now, timeout_seconds=30, in_schedule=True, window_start=None,
                                           previous=previous)
                transition = self._apply(db, app, broker, state, previous, decision.status, decision.reason, now, 30)
                db.commit()
                return transition

            try:
                cfg = effective_config(db, app, broker)
                schedule = app.schedule or broker.schedule
                in_schedule, window_start = window_status(schedule, now)
                skew = int(get_setting(db, "heartbeat.future_skew_seconds") or 60)
                until = now + timedelta(seconds=skew)
                if state.last_heartbeat_at is None:
                    lookback = timedelta(minutes=max(15, cfg.timeout * 4 // 60))
                else:
                    lookback = timedelta(seconds=max(cfg.timeout * 2, cfg.poll_interval * 3, 120))
                hits = self.fetch_heartbeats(app, cfg, now - lookback, until)
                if not hits and state.last_heartbeat_at is None:
                    hours = int(get_setting(db, "heartbeat.initial_lookback_hours") or 24)
                    hits = self.fetch_heartbeats(app, cfg, now - timedelta(hours=hours), until, size=1)
            except ElasticsearchUnavailable:
                db.rollback()
                raise
            except (MonitorConfigError, ElasticsearchQueryError) as exc:
                self._set_error(db, app, state, str(exc), now)
                db.commit()
                return None

            newest_host = None
            newest: datetime | None = None
            future_ignored = 0
            seen_ts: set[datetime] = set()
            rows = []
            for ts, host in hits:
                if ts > now + timedelta(seconds=skew):
                    future_ignored += 1
                    continue
                if ts in seen_ts:
                    continue  # duplicate documents with identical timestamps
                seen_ts.add(ts)
                rows.append({"application_id": app.id, "event_type": HeartbeatEventType.HEARTBEAT.value,
                             "event_ts": ts, "hostname": host, "details": {}, "created_at": now})
                if newest is None or ts > newest:
                    newest, newest_host = ts, host
            if rows:
                insert_ignore(
                    db, HeartbeatEvent.__table__, rows, index_elements=["application_id", "event_ts"],
                    index_where=HeartbeatEvent.__table__.c.event_type == HeartbeatEventType.HEARTBEAT.value,
                )
            if newest is not None and (state.last_heartbeat_at is None or newest > state.last_heartbeat_at):
                state.last_heartbeat_at = newest
                state.last_heartbeat_host = newest_host or state.last_heartbeat_host
            state.last_successful_poll_at = now
            state.in_schedule = in_schedule
            if state.last_error:
                state.last_error = None
                state.consecutive_errors = 0
            decision = evaluate_status(
                approved=True, enabled=True, last_heartbeat=state.last_heartbeat_at, now=now,
                timeout_seconds=cfg.timeout, in_schedule=in_schedule, window_start=window_start, previous=previous,
                never_seen_is_down=bool(get_setting(db, "heartbeat.never_seen_is_down")),
            )
            reason = decision.reason + (f"; {future_ignored} future-dated event(s) ignored" if future_ignored else "")
            transition = self._apply(db, app, broker, state, previous, decision.status, reason, now, cfg.timeout)
            db.commit()
            return transition

    # ------------------------------------------------------- transitions
    def _apply(
        self, db: Session, app: Application, broker: Broker, state: HeartbeatState,
        previous: AppStatus, new: AppStatus, reason: str, now: datetime, timeout: int,
    ) -> tuple[int, str, str] | None:
        state.status_reason = reason
        if new == previous:
            if new == AppStatus.UNHEALTHY:
                alert = alert_svc.find_open(db, f"hb_timeout:{app.id}")
                if alert is not None:
                    alert.last_updated_at = now
            return None
        state.status = new
        state.last_status_change_at = now
        db.add(HeartbeatEvent(application_id=app.id, event_type=HeartbeatEventType.STATUS_CHANGE, event_ts=now,
                              from_status=previous, to_status=new, hostname=state.last_heartbeat_host,
                              details={"reason": reason, "last_heartbeat_at":
                                       state.last_heartbeat_at.isoformat() if state.last_heartbeat_at else None}))
        dedup = f"hb_timeout:{app.id}"
        if new == AppStatus.UNHEALTHY:
            alert_svc.open_alert(
                db, dedup_key=dedup, alert_type=AlertType.HEARTBEAT_TIMEOUT, severity=AlertSeverity.CRITICAL,
                title=f"{broker.name} / {app.name}: heartbeat timeout",
                description=reason, broker=broker, application=app, source_host=state.last_heartbeat_host,
                details={"last_heartbeat_at": state.last_heartbeat_at.isoformat() if state.last_heartbeat_at else None,
                         "timeout_seconds": timeout},
                now=now,
            )
        elif previous == AppStatus.UNHEALTHY:
            open_alert = alert_svc.find_open(db, dedup)
            if open_alert is not None:
                alert_svc.resolve_alert(db, open_alert, now, note=f"Status changed to {new}")
                if new == AppStatus.HEALTHY:
                    duration = (now - open_alert.triggered_at).total_seconds()
                    open_alert.details = {**(open_alert.details or {}), "duration_seconds": int(duration)}
                    alert_svc.record_resolved_event(
                        db, dedup_key=f"hb_recovery:{app.id}:{open_alert.id}",
                        alert_type=AlertType.HEARTBEAT_RECOVERY, severity=AlertSeverity.INFO,
                        title=f"{broker.name} / {app.name}: heartbeat recovered",
                        description=f"Heartbeat resumed after {alert_svc.fmt_duration(duration)}",
                        broker=broker, application=app, source_host=state.last_heartbeat_host, related=open_alert,
                        details={"incident_alert_id": open_alert.id, "duration_seconds": int(duration),
                                 "last_heartbeat_at": state.last_heartbeat_at.isoformat() if state.last_heartbeat_at else None},
                        started_at=open_alert.triggered_at, now=now,
                    )
        logger.info("Application %s %s -> %s (%s)", app.id, previous, new, reason)
        return app.id, str(previous), str(new)

    # ------------------------------------------------------------ errors
    def _set_error(self, db: Session, app: Application, state: HeartbeatState, message: str, now: datetime) -> None:
        if state.last_error != message:
            db.add(HeartbeatEvent(application_id=app.id, event_type=HeartbeatEventType.MONITOR_ERROR, event_ts=now,
                                  details={"error": message[:1000]}))
        state.last_error = message[:2000]
        state.last_error_at = now
        state.consecutive_errors = (state.consecutive_errors or 0) + 1

    def _record_error(self, app_id: int, message: str, now: datetime) -> None:
        try:
            with self.session_factory() as db:
                app = db.get(Application, app_id)
                if app is None:
                    return
                from app.discovery.engine import ensure_state

                state = ensure_state(db, app)
                state.last_poll_at = now
                self._set_error(db, app, state, message, now)
                db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Could not record monitoring error for application %s", app_id)

    def _es_down(self, app_ids: list[int], message: str, now: datetime) -> None:
        with self.session_factory() as db:
            alert_svc.open_alert(
                db, dedup_key=ES_DEDUP_KEY, alert_type=AlertType.ELASTICSEARCH_CONNECTION_FAILURE,
                severity=AlertSeverity.CRITICAL, title="Elasticsearch unavailable",
                description=f"Heartbeat engine cannot reach Elasticsearch: {message[:500]}. "
                            "Application statuses are frozen until connectivity returns.",
                now=now,
            )
            for app_id in app_ids:
                state = db.get(HeartbeatState, app_id)
                if state is not None:
                    state.last_poll_at = now
                    state.last_error = f"Elasticsearch unavailable: {message[:500]}"
                    state.last_error_at = now
                    state.consecutive_errors = (state.consecutive_errors or 0) + 1
            db.commit()

    def _es_recovered(self, now: datetime) -> None:
        with self.session_factory() as db:
            alert = alert_svc.find_open(db, ES_DEDUP_KEY)
            if alert is None:
                return
            alert_svc.resolve_alert(db, alert, now, note="Elasticsearch reachable again")
            duration = (now - alert.triggered_at).total_seconds()
            alert_svc.record_resolved_event(
                db, dedup_key=f"system:elasticsearch:recovered:{alert.id}",
                alert_type=AlertType.ELASTICSEARCH_CONNECTION_FAILURE, severity=AlertSeverity.INFO,
                title="Elasticsearch connectivity restored",
                description=f"Elasticsearch reachable again after {alert_svc.fmt_duration(duration)}",
                related=alert, started_at=alert.triggered_at, now=now,
            )
            db.commit()
