"""Past activity of one application, read directly from Elasticsearch (read-only).

The platform's own database only knows what happened since it was installed; the logs
in Elasticsearch go back much further. This module answers "when did this application
run, did it send heartbeats, and what did it log?" for any window up to 90 days,
using the same index pattern, application field and broker filter as the heartbeat
engine, so another broker's logs are never mixed in.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.base import utcnow
from app.integrations.elasticsearch.client import ESGateway, scrub
from app.integrations.elasticsearch.fields import (
    first_scalar,
    get_path,
    heartbeat_query,
    parse_es_time,
    time_range_filter,
)
from app.models import Application
from app.monitoring.engine import HeartbeatEngine, MonitorConfigError, _equals, effective_config

RANGES = {1: "1h", 7: "1h", 30: "1d", 90: "1d"}  # days -> bucket size
RECENT_LOGS = 50        # latest non-heartbeat lines: what the application actually did
RECENT_HEARTBEATS = 10
MESSAGE_MAX = 600

_engines: dict[int, HeartbeatEngine] = {}
_lock = threading.Lock()


def _resolver(es: ESGateway) -> HeartbeatEngine:
    """Field resolution is cached per gateway (mapping lookups are not repeated per request)."""
    with _lock:
        eng = _engines.get(id(es))
        if eng is None:
            eng = HeartbeatEngine(None, es)  # type: ignore[arg-type]  # only .resolve() is used
            _engines.clear()
            _engines[id(es)] = eng
        return eng


def application_activity(db: Session, es: ESGateway, app: Application, days: int,
                         now: datetime | None = None) -> dict:
    if days not in RANGES:
        raise ValueError("days must be one of 1, 7, 30, 90")
    now = now or utcnow()
    since = now - timedelta(days=days)
    interval = RANGES[days]
    cfg = effective_config(db, app, app.broker)
    resolved, merged = _resolver(es).resolve(cfg.index_pattern, cfg.overrides)
    ts, app_field = resolved.get("timestamp"), resolved.get("application")
    if ts is None or app_field is None:
        raise MonitorConfigError("Timestamp or application field not found in the index mapping")
    hbq = heartbeat_query(resolved, [cfg.heartbeat_message])
    filters: list[dict] = [_equals(app_field, app.name)]
    if cfg.identity_field:
        info = merged.get(cfg.identity_field)
        if info is None:
            raise MonitorConfigError(f"Broker identity field '{cfg.identity_field}' not present in mapping")
        filters.append(_equals(info, cfg.identity_value or ""))
    scope = {"bool": {"filter": filters}}
    in_window = {"bool": {"filter": [*filters, time_range_filter(ts.field, since, now)]}}
    tz = cfg.timezone or get_settings().app_timezone
    level = resolved.get("level")

    aggs: dict = {
        "timeline": {
            "date_histogram": {
                "field": ts.field, "fixed_interval": interval, "time_zone": tz, "min_doc_count": 0,
                "extended_bounds": {"min": int(since.timestamp() * 1000), "max": int(now.timestamp() * 1000)},
            },
            "aggs": {"hb": {"filter": hbq}} if hbq else {},
        },
        "last_log": {"max": {"field": ts.field}},
    }
    if hbq:
        aggs["hb_total"] = {"filter": hbq, "aggs": {"last": {"max": {"field": ts.field}}}}
    if level and level.agg_field:
        aggs["levels"] = {"terms": {"field": level.agg_field, "size": 10}}
    msg = resolved.get("message")
    src_fields = [ts.field] + [f.field for f in (msg, level) if f]
    activity_q = {"bool": {"filter": in_window["bool"]["filter"], **({"must_not": [hbq]} if hbq else {})}}
    beats_q = {"bool": {"filter": [*in_window["bool"]["filter"], hbq]}} if hbq else in_window
    recent_body = lambda q, n: {"size": n, "track_total_hits": False, "_source": src_fields,  # noqa: E731
                                "sort": [{ts.field: {"order": "desc"}}], "query": q}
    searches = [
        (cfg.index_pattern, {"size": 0, "track_total_hits": True, "query": in_window, "aggs": aggs}),
        (cfg.index_pattern, recent_body(activity_q, RECENT_LOGS)),
        (cfg.index_pattern, recent_body(beats_q, RECENT_HEARTBEATS)),
        # when did this application first appear in the logs at all (any age)
        (cfg.index_pattern, {"size": 0, "track_total_hits": False, "query": scope,
                             "aggs": {"first": {"min": {"field": ts.field}}}}),
    ]
    main, recent, beats, first = es.msearch(searches)
    for r in (main, recent, beats, first):
        if "error" in r:
            raise MonitorConfigError(scrub(str(r["error"]))[:300])

    a = main.get("aggregations", {})
    buckets = []
    for b in a.get("timeline", {}).get("buckets", []):
        start = parse_es_time(b.get("key_as_string")) or datetime.fromtimestamp(b["key"] / 1000, tz=now.tzinfo)
        buckets.append({"start": start.isoformat(), "logs": b.get("doc_count", 0),
                        "heartbeats": b.get("hb", {}).get("doc_count", 0)})
    total = main.get("hits", {}).get("total", {})
    total = total.get("value", 0) if isinstance(total, dict) else int(total or 0)
    hb_total = a.get("hb_total", {})

    def _as_time(agg: dict | None) -> str | None:
        if not agg or agg.get("value") is None:
            return None
        t = parse_es_time(agg.get("value_as_string")) or datetime.fromtimestamp(agg["value"] / 1000, tz=now.tzinfo)
        return t.isoformat()

    def _lines(resp: dict) -> list[dict]:
        out = []
        for hit in resp.get("hits", {}).get("hits", []):
            src = hit.get("_source", {})
            t = parse_es_time(get_path(src, ts.field))
            text = first_scalar(get_path(src, msg.field)) if msg else None
            out.append({
                "time": t.isoformat() if t else None,
                "level": (str(first_scalar(get_path(src, level.field))) if level else None) or None,
                "message": (str(text)[:MESSAGE_MAX] if text is not None else None),
                "heartbeat": bool(text and cfg.heartbeat_message.lower() in str(text).lower()),
            })
        return out

    with_hb = sum(1 for b in buckets if b["heartbeats"])
    with_logs = sum(1 for b in buckets if b["logs"])
    return {
        "application": {"id": app.id, "name": app.name, "broker": app.broker.name, "broker_code": app.broker.code},
        "days": days,
        "interval": interval,
        "timezone": tz,
        "from": since.isoformat(),
        "to": now.isoformat(),
        "totals": {
            "logs": total,
            "heartbeats": hb_total.get("doc_count", 0),
            "periods": len(buckets),
            "periods_with_heartbeats": with_hb,
            "periods_with_logs": with_logs,
        },
        "first_seen_at": _as_time(first.get("aggregations", {}).get("first")),
        "last_log_at": _as_time(a.get("last_log")),
        "last_heartbeat_at": _as_time(hb_total.get("last")),
        "levels": [{"level": b["key"], "count": b["doc_count"]} for b in a.get("levels", {}).get("buckets", [])],
        "timeline": buckets,
        "recent_logs": _lines(recent),
        "recent_heartbeats": _lines(beats),
    }
