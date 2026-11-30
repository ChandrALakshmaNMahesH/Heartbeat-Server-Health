"""Client codes and application versions, read from each broker's existing logs (read-only).

* Client codes: log lines that contain `clients.keyword` ("clientcode") are read and every token
  matching `clients.pattern` (1-2 capital letters + 5-8 digits, e.g. A124468) is recorded per broker
  with the applications that logged it, first/last seen and number of lines.
* Versions: log lines that contain `versions.keyword` ("version") are read and the first group of
  `versions.pattern` is taken as the application's version; a new history row is written whenever an
  application's version changes.
* Only new lines are read on each run (a time cursor per broker); the first run reads the last
  `discovery.lookback_minutes` (7 days). At most MAX_LINES lines are read per broker per run.
* Searching a client's logs asks Elasticsearch directly, so it also finds lines older than the scan.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.integrations.elasticsearch.client import ESGateway, scrub
from app.integrations.elasticsearch.fields import FieldInfo, first_scalar, get_path, parse_es_time, time_range_filter
from app.models import Application, AppVersion, Broker, ClientCode, WorkerStatus
from app.monitoring.engine import HeartbeatEngine
from app.services.settings_service import get_setting

logger = logging.getLogger("logscan")
PAGE = 1000
MAX_LINES = 20_000
CURSOR_ROW = "logscan-cursor"
_resolvers: dict[int, HeartbeatEngine] = {}


@dataclass
class Scope:
    pattern: str
    ts: FieldInfo
    app: FieldInfo | None
    msg: FieldInfo
    filters: list[dict]


def _resolver(es: ESGateway) -> HeartbeatEngine:
    eng = _resolvers.get(id(es))
    if eng is None:
        _resolvers.clear()
        eng = _resolvers[id(es)] = HeartbeatEngine(None, es)  # type: ignore[arg-type]  # only .resolve() is used
    return eng


def broker_scopes(es: ESGateway, broker: Broker) -> list[Scope]:
    """Where a broker's logs are: one entry per enabled source (index pattern + field names)."""
    out = []
    for src in broker.sources:
        if not src.enabled:
            continue
        overrides = {k: v for k, v in {**get_settings().field_overrides, "application": src.application_field or "",
                                        "message": src.message_field or "", "timestamp": src.timestamp_field or ""}.items() if v}
        resolved, merged = _resolver(es).resolve(src.index_pattern, overrides)
        ts, msg = resolved.get("timestamp"), resolved.get("message")
        if ts is None or msg is None:
            continue
        filters: list[dict] = []
        if src.identity_field:
            info = merged.get(src.identity_field)
            if info is None:
                continue
            filters.append({"term": {info.agg_field: src.identity_value}} if info.agg_field
                           else {"match_phrase": {info.field: src.identity_value}})
        out.append(Scope(src.index_pattern, ts, resolved.get("application"), msg, filters))
    return out


def contains(info: FieldInfo, word: str) -> dict:
    """Lines whose message contains the word (text field: phrase match; keyword field: wildcard)."""
    if info.type == "text":
        return {"match_phrase": {info.field: word}}
    return {"wildcard": {info.agg_field or info.field: {"value": f"*{word}*", "case_insensitive": True}}}


def contains_part(info: FieldInfo, text: str) -> dict:
    """Like contains(), but a single word also matches inside longer words: "NIFTY" finds "symbol:NIFTY26D0125950PE"."""
    if info.type != "text" or any(ch.isspace() for ch in text):
        return contains(info, text)
    safe = text.replace("\\", "").replace("*", "").replace("?", "").lower()
    return {"bool": {"should": [contains(info, text),
                                {"wildcard": {info.field: {"value": f"*{safe}*", "case_insensitive": True}}}],
                     "minimum_should_match": 1}}


def _lines(es: ESGateway, sc: Scope, word: str, since: datetime, until: datetime, limit: int = MAX_LINES):
    """Matching lines newest first: (time, application, message)."""
    q = {"bool": {"filter": [*sc.filters, time_range_filter(sc.ts.field, since, until), contains(sc.msg, word)]}}
    src_fields = [sc.ts.field, sc.msg.field] + ([sc.app.field] if sc.app else [])
    body: dict = {"size": PAGE, "track_total_hits": False, "_source": src_fields, "query": q,
                  "sort": [{sc.ts.field: {"order": "desc"}}, {"_doc": {"order": "desc"}}]}
    got = 0
    while got < limit:
        hits = es.search(sc.pattern, body).get("hits", {}).get("hits", [])
        for h in hits:
            s = h.get("_source", {})
            t = parse_es_time(get_path(s, sc.ts.field))
            app = first_scalar(get_path(s, sc.app.field)) if sc.app else None
            text = first_scalar(get_path(s, sc.msg.field))
            if t is not None and text is not None:
                yield t, (str(app) if app is not None else None), str(text)
        got += len(hits)
        if len(hits) < PAGE or "sort" not in (hits[-1] if hits else {}):
            return
        body["search_after"] = hits[-1]["sort"]


# --------------------------------------------------------------- scanning
def _cursor(db: Session) -> WorkerStatus:
    row = db.get(WorkerStatus, CURSOR_ROW)
    if row is None:
        row = WorkerStatus(name=CURSOR_ROW, status="RUNNING", details={})
        db.add(row)
    return row


def scan_all(db: Session, es: ESGateway, now: datetime) -> dict:
    clients_on, versions_on = bool(get_setting(db, "clients.enabled")), bool(get_setting(db, "versions.enabled"))
    if not clients_on and not versions_on:
        return {"enabled": False}
    lookback = timedelta(minutes=int(get_setting(db, "discovery.lookback_minutes") or 10080))
    until = now - timedelta(seconds=30)                    # leave room for late-arriving lines
    row = _cursor(db)
    cur = dict(row.details or {})
    stats = {"clients": 0, "versions": 0, "brokers": 0}
    for broker in db.query(Broker).filter(Broker.enabled.is_(True)).all():
        try:
            scopes = broker_scopes(es, broker)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Log scan: fields for %s not available: %s", broker.code, scrub(str(exc))[:200])
            continue
        stats["brokers"] += 1
        for kind, on in (("clients", clients_on), ("versions", versions_on)):
            if not on:
                continue
            key = f"{kind}:{broker.code}"
            since = parse_es_time(cur.get(key)) or (now - lookback)
            n = 0
            for sc in scopes:
                n += (_scan_clients if kind == "clients" else _scan_versions)(db, es, broker, sc, since, until)
            stats[kind] += n
            cur[key] = until.isoformat()
    row.details = cur
    row.last_success_at = now
    db.flush()
    return stats


def _scan_clients(db: Session, es: ESGateway, broker: Broker, sc: Scope, since: datetime, until: datetime) -> int:
    rx = re.compile(get_setting(db, "clients.pattern"))
    word = get_setting(db, "clients.keyword") or "clientcode"
    found: dict[str, dict] = {}
    for t, app, text in _lines(es, sc, word, since, until):
        for code in set(rx.findall(text)):
            code = code if isinstance(code, str) else code[0]
            f = found.setdefault(code, {"first": t, "last": t, "apps": set(), "n": 0})
            f["first"], f["last"] = min(f["first"], t), max(f["last"], t)
            f["n"] += 1
            if app:
                f["apps"].add(app)
    for code, f in found.items():
        row = db.query(ClientCode).filter_by(broker_id=broker.id, code=code).one_or_none()
        if row is None:
            row = ClientCode(broker_id=broker.id, code=code, applications=[], first_seen_at=f["first"],
                             last_seen_at=f["last"], lines=0)
            db.add(row)
        row.first_seen_at = min(row.first_seen_at, f["first"])
        row.last_seen_at = max(row.last_seen_at, f["last"])
        row.lines += f["n"]
        row.applications = sorted(set(row.applications or []) | f["apps"])
    db.flush()
    return len(found)


def _scan_versions(db: Session, es: ESGateway, broker: Broker, sc: Scope, since: datetime, until: datetime) -> int:
    rx = re.compile(get_setting(db, "versions.pattern"))
    word = get_setting(db, "versions.keyword") or "version"
    events = []
    for t, app, text in _lines(es, sc, word, since, until):
        m = rx.search(text)
        if m and app:
            events.append((t, app, m.group(1), text))
    changes = 0
    for t, app, version, text in sorted(events):              # oldest first, so history is in order
        if record_version(db, broker, app, version, t, source="LOG", sample=text[:300]):
            changes += 1
    db.flush()
    return changes


def current_version(db: Session, broker_id: int, app: str) -> AppVersion | None:
    return (db.query(AppVersion).filter_by(broker_id=broker_id, application_name=app)
            .order_by(AppVersion.first_seen_at.desc(), AppVersion.id.desc()).first())


def record_version(db: Session, broker: Broker, app: str, version: str, when: datetime, *, source: str,
                   sample: str | None = None, user: str | None = None, note: str | None = None) -> bool:
    """Returns True when this is a new version for the application (a history row was added)."""
    cur = current_version(db, broker.id, app)
    if cur is not None and cur.version == version:
        cur.last_seen_at = max(cur.last_seen_at, when)
        return False
    if cur is not None and source == "LOG" and when < cur.first_seen_at:
        return False                                          # an older line than what we already know
    db.add(AppVersion(broker_id=broker.id, application_name=app, version=version, source=source,
                      first_seen_at=when, last_seen_at=when, recorded_by=user, note=note, sample=sample))
    db.flush()
    return True


# ----------------------------------------------------------- client logs
def client_logs(db: Session, es: ESGateway, broker: Broker, code: str, days: int, app: str | None, limit: int = 300) -> dict:
    """Every log line of one broker that mentions the client code (newest first), plus counts per application."""
    out = _search(es, broker, days, app, lambda sc: [contains(sc.msg, code)], lambda sc: [], limit)
    return {"code": code, **out}


def find_clients(db: Session, es: ESGateway, broker: Broker, text: str, days: int, limit: int = 500,
                 since: datetime | None = None, until: datetime | None = None) -> dict:
    """Which clients a detail belongs to, when the client code is not known: client log lines that also contain
    the text (an order number, a symbol, an amount, an IP ...), grouped by the client code found in each line."""
    rx = re.compile(get_setting(db, "clients.pattern"))
    keyword = str(get_setting(db, "clients.keyword") or "clientcode")
    out = _search(es, broker, days, None, lambda sc: [contains(sc.msg, keyword), contains_part(sc.msg, text)], lambda sc: [], limit,
                  since=since, until=until)
    found: dict[str, dict] = {}
    for ln in out["lines"]:
        for code in dict.fromkeys(rx.findall(ln["message"] or "")):
            code = code if isinstance(code, str) else code[0]
            f = found.setdefault(code, {"code": code, "lines": 0, "applications": [], "last_seen_at": ln["time"], "sample": ln["message"]})
            f["lines"] += 1
            if ln["application"] and ln["application"] not in f["applications"]:
                f["applications"].append(ln["application"])
    items = sorted(found.values(), key=lambda x: (-x["lines"], x["code"]))
    return {"text": text, "days": days, "lines_read": len(out["lines"]), "items": items}


ERROR_WORDS = ("error", "exception", "failed", "failure", "fatal", "timeout")


def general_logs(db: Session, es: ESGateway, broker: Broker, days: int, app: str | None, text: str | None,
                 errors_only: bool, hide_heartbeats: bool, limit: int = 300) -> dict:
    """A broker's log lines that belong to no client (no client-code keyword), newest first.

    Optional: only lines containing `text`, only error-like lines, and heartbeat lines left out."""
    keyword = str(get_setting(db, "clients.keyword") or "clientcode")
    beats = set()
    if hide_heartbeats:
        beats = {broker.default_heartbeat_message or "HeartBeat : OK"}
        beats |= {a.expected_heartbeat_message for a in db.query(Application).filter(Application.broker_id == broker.id)
                  if a.expected_heartbeat_message}

    def must(sc: Scope) -> list:
        out = [contains(sc.msg, text.strip())] if text and text.strip() else []
        if errors_only:
            out.append({"bool": {"should": [contains(sc.msg, w) for w in ERROR_WORDS], "minimum_should_match": 1}})
        return out

    def must_not(sc: Scope) -> list:
        return [contains(sc.msg, keyword)] + [contains(sc.msg, m) for m in sorted(beats)]

    return {"keyword": keyword, **_search(es, broker, days, app, must, must_not, limit)}


def _search(es: ESGateway, broker: Broker, days: int, app: str | None, must, must_not, limit: int,
            since: datetime | None = None, until: datetime | None = None) -> dict:
    now = until or datetime.now().astimezone()
    since = since or now - timedelta(days=days)
    lines, per_app = [], {}
    for sc in broker_scopes(es, broker):
        q = {"bool": {"filter": [*sc.filters, time_range_filter(sc.ts.field, since, now), *must(sc)]}}
        excl = must_not(sc)
        if excl:
            q["bool"]["must_not"] = excl
        if app and sc.app:
            q["bool"]["filter"].append({"term": {sc.app.agg_field: app}} if sc.app.agg_field
                                       else {"match_phrase": {sc.app.field: app}})
        body = {"size": limit, "track_total_hits": True, "query": q,
                "_source": [sc.ts.field, sc.msg.field] + ([sc.app.field] if sc.app else []),
                "sort": [{sc.ts.field: {"order": "desc"}}]}
        if sc.app and sc.app.agg_field:
            body["aggs"] = {"apps": {"terms": {"field": sc.app.agg_field, "size": 50}}}
        r = es.search(sc.pattern, body)
        for b in r.get("aggregations", {}).get("apps", {}).get("buckets", []):
            per_app[b["key"]] = per_app.get(b["key"], 0) + b["doc_count"]
        for h in r.get("hits", {}).get("hits", []):
            s = h.get("_source", {})
            t = parse_es_time(get_path(s, sc.ts.field))
            a = first_scalar(get_path(s, sc.app.field)) if sc.app else None
            m = first_scalar(get_path(s, sc.msg.field))
            lines.append({"time": t.isoformat() if t else None, "application": a, "message": str(m)[:1000] if m is not None else None})
    lines.sort(key=lambda x: x["time"] or "", reverse=True)
    return {"days": days, "applications": [{"name": k, "lines": v} for k, v in sorted(per_app.items(), key=lambda kv: -kv[1])],
            "lines": lines[:limit]}


def test_pattern(db: Session, es: ESGateway, kind: str, pattern: str, keyword: str, hours: int = 24) -> list[dict]:
    """What a pattern would find in the last hours of each broker's logs (for the Test button)."""
    rx = re.compile(pattern)
    now = datetime.now().astimezone()
    out = []
    for broker in db.query(Broker).filter(Broker.enabled.is_(True)).order_by(Broker.code).all():
        found: dict[str, int] = {}
        sample = None
        for sc in broker_scopes(es, broker):
            for _t, app, text in _lines(es, sc, keyword, now - timedelta(hours=hours), now, limit=2000):
                if kind == "clients":
                    for c in set(rx.findall(text)):
                        c = c if isinstance(c, str) else c[0]
                        found[c] = found.get(c, 0) + 1
                        sample = sample or text[:300]
                else:
                    m = rx.search(text)
                    if m:
                        label = f"{app or '?'} {m.group(1)}"
                        found[label] = found.get(label, 0) + 1
                        sample = sample or text[:300]
        out.append({"broker": broker.code, "name": broker.name, "found": sorted(found, key=lambda k: -found[k])[:30],
                    "count": len(found), "sample": sample})
    return out
