"""Elasticsearch index inventory, source investigation and source -> broker mapping."""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, PageParams, client_ip, get_db, get_es, page_params, paginate, require_perm
from app.core.config import get_settings
from app.core.errors import AppError, BadRequest, Conflict, NotFound, ServiceUnavailable
from app.core.permissions import (
    P_MAPPING_CONFIRM,
    P_MAPPING_WRITE,
    P_SOURCE_INDEX_READ,
    P_SOURCE_READ,
    P_SOURCE_SCAN,
)
from app.database.base import utcnow
from app.integrations.elasticsearch.client import ElasticsearchQueryError, ElasticsearchUnavailable, ESGateway
from app.integrations.elasticsearch.fields import (
    ROLE_CANDIDATES,
    flatten_mapping_response,
    heartbeat_query,
    parse_es_time,
    resolution_summary,
    resolve_roles,
    sanitize_document,
    time_range_filter,
)
from app.models import Broker, BrokerSource, Host, ScanRun, SourceInvestigation, SourceMapping
from app.models.enums import MappingStatus, ScanKind, ScanStatus
from app.schemas import serializers as ser
from app.schemas.common import (
    IgnoreIn,
    InvestigationScanIn,
    SourceMappingConfirm,
    SourceMappingIn,
    SourceMappingUpdate,
)
from app.services.audit import audit
from app.services.settings_service import get_setting
from app.source_investigation.service import (
    ScanAlreadyRunning,
    default_window,
    recompute_identification,
    run_scan,
)

router = APIRouter(prefix="/sources", tags=["Sources & Investigation"])

INDEX_NAME = re.compile(r"^[A-Za-z0-9_@.\-*]+$")
_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()
CACHE_TTL = 60


def _cached(key: str, fn):
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_TTL:
            return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (now, value)
    return value


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _es_call(fn):
    try:
        return fn()
    except ElasticsearchUnavailable as exc:
        raise ServiceUnavailable(f"Elasticsearch unavailable: {exc}", code="elasticsearch_unavailable") from exc
    except ElasticsearchQueryError as exc:
        raise AppError(400, "elasticsearch_query_error", str(exc)) from exc


def _check_index(name: str) -> str:
    if not INDEX_NAME.match(name) or name.startswith("-") or len(name) > 255:
        raise BadRequest("Invalid index name or pattern")
    return name


# ------------------------------------------------------------------ indices
def _inventory(es: ESGateway) -> list[dict]:
    s = get_settings()
    rows = es.cat_indices("*")
    if s.es_exclude_hidden:
        rows = [r for r in rows if not str(r.get("index", "")).startswith(".")]
    mappings: dict = {}
    if rows:   # in chunks: the index names go into the URL, which Elasticsearch limits to 4096 bytes
        from app.source_investigation.analyzer import chunk_indices
        for expr in chunk_indices([r["index"] for r in rows]):
            mappings.update(flatten_mapping_response(es.get_mapping(expr)))
    out = []
    searches = []
    for r in rows:
        idx = r["index"]
        flat = mappings.get(idx, {})
        resolved = resolve_roles(flat, s.field_overrides, s.es_default_timestamp_field)
        ts = resolved.get("timestamp")
        created = r.get("creation.date")
        item = {
            "index": idx,
            "health": r.get("health"),
            "status": r.get("status"),
            "primary_shards": int(r["pri"]) if r.get("pri") not in (None, "") else None,
            "replicas": int(r["rep"]) if r.get("rep") not in (None, "") else None,
            "document_count": int(r["docs.count"]) if r.get("docs.count") not in (None, "") else None,
            "size_bytes": int(r["store.size"]) if r.get("store.size") not in (None, "") else None,
            "created_at": parse_es_time(int(created)).isoformat() if created not in (None, "") else None,
            "timestamp_field": ts.field if ts else None,
            "field_count": len(flat),
            "detected_fields": {
                role: (info.field if info else None)
                for role, info in resolved.items()
                if role in ("application", "broker", "environment", "hostname", "host_ip", "agent_name",
                            "level", "message", "message_template", "service", "log_path")
            },
            "latest_document_at": None,
            "earliest_document_at": None,
        }
        if ts:
            searches.append((idx, {"size": 0, "track_total_hits": False,
                                   "aggs": {"max": {"max": {"field": ts.field}}, "min": {"min": {"field": ts.field}}}}))
        out.append(item)
    by_index = {i["index"]: i for i in out}
    for start in range(0, len(searches), 50):  # chunked msearch; top-level min/max use index metadata
        chunk = searches[start:start + 50]
        for (idx, _), resp in zip(chunk, es.msearch(chunk)):
            aggs = resp.get("aggregations") or {}
            by_index[idx]["latest_document_at"] = _fmt(aggs.get("max"))
            by_index[idx]["earliest_document_at"] = _fmt(aggs.get("min"))
    return out


def _fmt(agg: dict | None) -> str | None:
    if not agg:
        return None
    t = parse_es_time(agg.get("value_as_string") or agg.get("value"))
    return t.isoformat() if t else None


@router.get("/indices")
def list_indices(
    q: str | None = Query(None, max_length=200),
    refresh: bool = False,
    sort: str = Query("index", pattern="^(index|document_count|size_bytes|latest_document_at|created_at)$"),
    order: str = Query("asc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    scope: AccessScope = Depends(require_perm(P_SOURCE_INDEX_READ)),
    es: ESGateway = Depends(get_es),
):
    if refresh:
        clear_cache()
    items = _es_call(lambda: _cached("inventory", lambda: _inventory(es)))
    if q:
        items = [i for i in items if q.lower() in i["index"].lower()]
    items = sorted(items, key=lambda i: (i.get(sort) is None, i.get(sort) or 0 if sort != "index" else i["index"]),
                   reverse=order == "desc")
    from app.integrations.elasticsearch.fields import derive_index_pattern

    patterns: dict[str, dict] = {}
    for i in items:
        p = derive_index_pattern(i["index"])
        agg = patterns.setdefault(p, {"pattern": p, "indices": 0, "document_count": 0, "latest_document_at": None})
        agg["indices"] += 1
        agg["document_count"] += i["document_count"] or 0
        if i["latest_document_at"] and (agg["latest_document_at"] is None or i["latest_document_at"] > agg["latest_document_at"]):
            agg["latest_document_at"] = i["latest_document_at"]
    total = len(items)
    start = (page - 1) * page_size
    return {"items": items[start:start + page_size], "total": total, "page": page, "page_size": page_size,
            "patterns": sorted(patterns.values(), key=lambda x: x["pattern"])}


@router.get("/indices/{name}/mappings")
def index_mappings(name: str = Path(..., max_length=255), scope: AccessScope = Depends(require_perm(P_SOURCE_INDEX_READ)),
                   es: ESGateway = Depends(get_es)):
    _check_index(name)
    s = get_settings()
    resp = _es_call(lambda: es.get_mapping(name))
    flat_by_index = flatten_mapping_response(resp)
    if not flat_by_index:
        raise NotFound("Index")
    result = []
    for idx, flat in sorted(flat_by_index.items())[:50]:
        resolved = resolve_roles(flat, s.field_overrides, s.es_default_timestamp_field)
        candidate_fields = {c for cands in ROLE_CANDIDATES.values() for c in cands}
        result.append({
            "index": idx,
            "fields": [{"field": f.field, "type": f.type, "aggregatable_as": f.agg_field,
                        "is_candidate": f.field in candidate_fields}
                       for f in sorted(flat.values(), key=lambda x: x.field)],
            "resolved_roles": resolution_summary(resolved),
        })
    return {"indices": result, "total_indices": len(flat_by_index)}


@router.get("/indices/{name}/documents")
def index_documents(
    name: str = Path(..., max_length=255),
    start: datetime | None = None,
    end: datetime | None = None,
    application: str | None = Query(None, max_length=255),
    host: str | None = Query(None, max_length=255),
    broker_value: str | None = Query(None, max_length=255),
    heartbeat_only: bool = False,
    text: str | None = Query(None, max_length=200, description="Simple text search on message fields"),
    size: int = Query(25, ge=1, le=100),
    search_after: str | None = Query(None, max_length=64, description="Cursor returned as next_cursor"),
    scope: AccessScope = Depends(require_perm(P_SOURCE_INDEX_READ)),
    db: Session = Depends(get_db),
    es: ESGateway = Depends(get_es),
):
    """Time-bounded sample of raw documents (max 7-day window, 100 docs per page)."""
    _check_index(name)
    s = get_settings()
    end = (end or utcnow()).astimezone(timezone.utc)
    start = (start or end - timedelta(hours=1)).astimezone(timezone.utc)
    if start >= end:
        raise BadRequest("start must be before end")
    if end - start > timedelta(days=7):
        raise BadRequest("Time window may not exceed 7 days")
    flat_by_index = flatten_mapping_response(_es_call(lambda: es.get_mapping(name)))
    if not flat_by_index:
        raise NotFound("Index")
    merged = {}
    for flat in flat_by_index.values():
        for k, v in flat.items():
            merged.setdefault(k, v)
    resolved = resolve_roles(merged, s.field_overrides, s.es_default_timestamp_field)
    ts = resolved.get("timestamp")
    if ts is None:
        raise BadRequest("Index has no date timestamp field; documents cannot be listed in a bounded way")
    filters: list[dict] = [time_range_filter(ts.field, start, end)]

    def eq(role: str, value: str) -> dict:
        info = resolved.get(role)
        if info is None:
            raise BadRequest(f"No {role} field detected in this index")
        return {"term": {info.agg_field: value}} if info.agg_field else {"match_phrase": {info.field: value}}

    if application:
        filters.append(eq("application", application))
    if host:
        filters.append({"bool": {"should": [eq("hostname", host), eq("hostname", host.lower())],
                                 "minimum_should_match": 1}})
    if broker_value:
        filters.append(eq("broker", broker_value))
    if heartbeat_only:
        msg = get_setting(db, "heartbeat.default_message") or "HeartBeat : OK"
        hbq = heartbeat_query(resolved, [msg])
        if hbq is None:
            raise BadRequest("No message field detected in this index")
        filters.append(hbq)
    if text:
        fields = [r.field for r in (resolved.get("message"), resolved.get("message_template")) if r and r.type == "text"]
        if not fields:
            raise BadRequest("No full-text message field detected in this index")
        filters.append({"simple_query_string": {"query": text, "fields": fields, "default_operator": "and"}})
    body: dict = {"size": size, "track_total_hits": 10000, "sort": [{ts.field: {"order": "desc"}}, {"_doc": "desc"}],
                  "query": {"bool": {"filter": filters}}}
    if search_after:
        try:
            a, b = search_after.split(":", 1)
            body["search_after"] = [int(a), int(b)]
        except ValueError as exc:
            raise BadRequest("Invalid cursor") from exc
    resp = _es_call(lambda: es.search(name, body))
    hits = resp.get("hits", {}).get("hits", [])
    docs = [{"_index": h.get("_index"), "_id": h.get("_id"),
             "_timestamp": (parse_es_time(h["sort"][0]).isoformat() if h.get("sort") else None),
             "_source": sanitize_document(h.get("_source", {}), s.es_sample_source_max_chars)} for h in hits]
    next_cursor = None
    if len(hits) == size and hits[-1].get("sort") and len(hits[-1]["sort"]) == 2:
        next_cursor = f"{int(hits[-1]['sort'][0])}:{int(hits[-1]['sort'][1])}"
    total = resp.get("hits", {}).get("total")
    return {"items": docs, "total": total.get("value") if isinstance(total, dict) else total,
            "total_relation": total.get("relation") if isinstance(total, dict) else "eq",
            "next_cursor": next_cursor, "window": {"start": start.isoformat(), "end": end.isoformat()},
            "resolved_roles": resolution_summary(resolved)}


# ---------------------------------------------------------- investigations
def _scoped_sources(db: Session, scope: AccessScope):
    q = db.query(SourceInvestigation)
    if not scope.is_super:
        if not scope.broker_ids:
            return q.filter(SourceInvestigation.id < 0)
        q = q.filter(or_(SourceInvestigation.broker_id.in_(scope.broker_ids),
                         SourceInvestigation.suggested_broker_id.in_(scope.broker_ids)))
    return q


def _get_source(db: Session, scope: AccessScope, sid: int) -> SourceInvestigation:
    row = _scoped_sources(db, scope).filter(SourceInvestigation.id == sid).one_or_none()
    if row is None:
        raise NotFound("Source")
    return row


SOURCE_SORT = {
    "last_seen_at": SourceInvestigation.last_seen_at, "first_seen_at": SourceInvestigation.first_seen_at,
    "application_name": SourceInvestigation.application_name, "hostname": SourceInvestigation.hostname,
    "index_name": SourceInvestigation.index_name, "document_count": SourceInvestigation.document_count,
    "heartbeat_count": SourceInvestigation.heartbeat_count, "status": SourceInvestigation.status,
}


@router.get("/investigations")
def list_investigations(
    p: PageParams = Depends(page_params),
    status: str | None = Query(None, pattern="^(CONFIRMED|PROBABLE|UNRESOLVED|CONFLICTING|IGNORED)$"),
    mapping_status: str | None = Query(None, pattern="^(UNMAPPED|PENDING|CONFIRMED|REJECTED|CONFLICTING)$"),
    index_pattern: str | None = Query(None, max_length=255),
    index: str | None = Query(None, max_length=255),
    application: str | None = Query(None, max_length=255),
    host: str | None = Query(None, max_length=255),
    broker_id: int | None = None,
    unassigned: bool = False,
    environment: str | None = Query(None, max_length=64),
    seen_after: datetime | None = None,
    seen_before: datetime | None = None,
    has_heartbeats: bool | None = None,
    scope: AccessScope = Depends(require_perm(P_SOURCE_READ)),
    db: Session = Depends(get_db),
):
    q = _scoped_sources(db, scope)
    if status:
        q = q.filter(SourceInvestigation.status == status)
    if mapping_status:
        q = q.filter(SourceInvestigation.mapping_status == mapping_status)
    if index_pattern:
        q = q.filter(SourceInvestigation.index_pattern == index_pattern)
    if index:
        q = q.filter(SourceInvestigation.index_name.ilike(f"%{index}%"))
    if application:
        q = q.filter(SourceInvestigation.application_name.ilike(f"%{application}%"))
    if host:
        q = q.filter(or_(SourceInvestigation.hostname.ilike(f"%{host}%"),
                         cast(SourceInvestigation.host_ips, String).ilike(f"%{host}%")))
    if broker_id is not None:
        q = q.filter(or_(SourceInvestigation.broker_id == broker_id, SourceInvestigation.suggested_broker_id == broker_id))
    if unassigned:
        q = q.filter(SourceInvestigation.broker_id.is_(None))
    if environment:
        q = q.filter(SourceInvestigation.environment == environment)
    if seen_after:
        q = q.filter(SourceInvestigation.last_seen_at >= seen_after)
    if seen_before:
        q = q.filter(SourceInvestigation.last_seen_at <= seen_before)
    if has_heartbeats is True:
        q = q.filter(SourceInvestigation.heartbeat_count > 0)
    elif has_heartbeats is False:
        q = q.filter(or_(SourceInvestigation.heartbeat_count.is_(None), SourceInvestigation.heartbeat_count == 0))
    if p.q:
        like = f"%{p.q}%"
        q = q.filter(or_(SourceInvestigation.application_name.ilike(like), SourceInvestigation.hostname.ilike(like),
                         SourceInvestigation.index_name.ilike(like), SourceInvestigation.broker_value.ilike(like),
                         SourceInvestigation.agent_name.ilike(like)))
    return paginate(q, p, SOURCE_SORT, SourceInvestigation.last_seen_at, ser.source)


@router.get("/investigations/{source_id}")
def get_investigation(source_id: int, scope: AccessScope = Depends(require_perm(P_SOURCE_READ)),
                      db: Session = Depends(get_db)):
    row = _get_source(db, scope, source_id)
    out = ser.source(row, include_sample=True)
    out["mappings"] = [ser.source_mapping(m) for m in db.query(SourceMapping)
                       .filter(SourceMapping.source_investigation_id == row.id)
                       .order_by(SourceMapping.proposed_at.desc()).all()]
    host = db.get(Host, row.host_id) if row.host_id else None
    out["host"] = ser.host(host) if host else None
    duplicates = (
        _scoped_sources(db, scope)
        .filter(SourceInvestigation.application_name == row.application_name, SourceInvestigation.id != row.id)
        .order_by(SourceInvestigation.last_seen_at.desc().nullslast()).limit(25).all()
        if row.application_name else []
    )
    out["same_application_sources"] = [ser.source(d) for d in duplicates]
    return out


@router.post("/investigations/scan")
def scan(body: InvestigationScanIn, request: Request, scope: AccessScope = Depends(require_perm(P_SOURCE_SCAN)),
         db: Session = Depends(get_db), es: ESGateway = Depends(get_es)):
    patterns = [body.index_pattern] if body.index_pattern else list(
        get_setting(db, "discovery.index_patterns") or get_settings().index_pattern_list)
    start, end = default_window(db, body.lookback_hours)
    try:
        run, rows = run_scan(db, es, kind=ScanKind.INVESTIGATION, patterns=patterns, start=start, end=end,
                             triggered_by=scope.user.username)
    except ScanAlreadyRunning as exc:
        raise Conflict(str(exc)) from exc
    except (ElasticsearchUnavailable, ElasticsearchQueryError) as exc:
        db.rollback()
        db.add(ScanRun(kind=ScanKind.INVESTIGATION, status=ScanStatus.FAILED, started_at=start, finished_at=utcnow(),
                       params={"patterns": patterns}, error=str(exc)[:2000], triggered_by=scope.user.username))
        db.commit()
        if isinstance(exc, ElasticsearchUnavailable):
            raise ServiceUnavailable(f"Elasticsearch unavailable: {exc}", code="elasticsearch_unavailable") from exc
        raise AppError(400, "elasticsearch_query_error", str(exc)) from exc
    audit(db, scope.user, "sources.scan", "scan_run", run.id, {"patterns": patterns,
                                                               "lookback_hours": body.lookback_hours},
          client_ip(request))
    clear_cache()
    return ser.scan_run(run)


@router.get("/scans")
def scan_runs(p: PageParams = Depends(page_params), kind: str | None = Query(None, pattern="^(INVESTIGATION|DISCOVERY)$"),
              scope: AccessScope = Depends(require_perm(P_SOURCE_READ)), db: Session = Depends(get_db)):
    q = db.query(ScanRun)
    if kind:
        q = q.filter(ScanRun.kind == kind)
    return paginate(q, p, {"started_at": ScanRun.started_at}, ScanRun.started_at, ser.scan_run)


@router.post("/investigations/{source_id}/ignore")
def ignore_source(source_id: int, body: IgnoreIn, request: Request,
                  scope: AccessScope = Depends(require_perm(P_MAPPING_WRITE)), db: Session = Depends(get_db)):
    row = _get_source(db, scope, source_id)
    row.ignored = body.ignored
    row.ignored_reason = body.reason if body.ignored else None
    recompute_identification(db, [row])
    audit(db, scope.user, "sources.ignore" if body.ignored else "sources.unignore", "source_investigation", row.id,
          {"reason": body.reason}, client_ip(request))
    return ser.source(row)


@router.get("/inventory")
def inventory(scope: AccessScope = Depends(require_perm(P_SOURCE_READ)), db: Session = Depends(get_db)):
    """Index-pattern level roll-up of observed sources (from persisted investigations)."""
    q = _scoped_sources(db, scope)
    rows = q.with_entities(
        SourceInvestigation.index_pattern,
        func.count(SourceInvestigation.id),
        func.count(func.distinct(SourceInvestigation.application_name)),
        func.count(func.distinct(SourceInvestigation.hostname)),
        func.min(SourceInvestigation.first_seen_at),
        func.max(SourceInvestigation.last_seen_at),
        func.sum(SourceInvestigation.document_count),
        func.sum(SourceInvestigation.heartbeat_count),
    ).group_by(SourceInvestigation.index_pattern).all()
    status_rows = q.with_entities(SourceInvestigation.index_pattern, SourceInvestigation.status, func.count()).group_by(
        SourceInvestigation.index_pattern, SourceInvestigation.status).all()
    statuses: dict[str, dict] = {}
    for p, st, n in status_rows:
        statuses.setdefault(p, {})[st] = n
    return {"items": [
        {"index_pattern": r[0], "sources": r[1], "applications": r[2], "hosts": r[3],
         "first_seen_at": r[4].isoformat() if r[4] else None, "last_seen_at": r[5].isoformat() if r[5] else None,
         "documents_in_last_window": int(r[6] or 0), "heartbeats_in_last_window": int(r[7] or 0),
         "status_counts": statuses.get(r[0], {})}
        for r in sorted(rows, key=lambda x: x[0])
    ]}


# ------------------------------------------------------------------ mappings
@router.get("/mappings")
def list_mappings(p: PageParams = Depends(page_params),
                  status: str | None = Query(None, pattern="^(PENDING|CONFIRMED|REJECTED)$"),
                  broker_id: int | None = None,
                  scope: AccessScope = Depends(require_perm(P_SOURCE_READ)), db: Session = Depends(get_db)):
    q = scope.filter_brokers(db.query(SourceMapping), SourceMapping.broker_id)
    if status:
        q = q.filter(SourceMapping.status == status)
    if broker_id:
        q = q.filter(SourceMapping.broker_id == broker_id)
    return paginate(q, p, {"proposed_at": SourceMapping.proposed_at}, SourceMapping.proposed_at, ser.source_mapping)


@router.post("/mappings", status_code=201)
def create_mapping(body: SourceMappingIn, request: Request, scope: AccessScope = Depends(require_perm(P_MAPPING_WRITE)),
                   db: Session = Depends(get_db)):
    row = _get_source(db, scope, body.source_investigation_id)
    broker = db.get(Broker, body.broker_id)
    if broker is None:
        raise BadRequest("Broker does not exist")
    scope.require_broker(broker.id, "Broker")
    if db.query(SourceMapping).filter(SourceMapping.source_investigation_id == row.id,
                                      SourceMapping.status == MappingStatus.PENDING).first():
        raise Conflict("A pending mapping already exists for this source; update or confirm it")
    m = SourceMapping(source_investigation_id=row.id, broker_id=broker.id, status=MappingStatus.PENDING,
                      notes=body.notes, proposed_by=scope.user.username, updated_by=scope.user.username)
    db.add(m)
    if row.mapping_status in (MappingStatus.UNMAPPED, MappingStatus.REJECTED):
        row.mapping_status = MappingStatus.PENDING
    db.flush()
    audit(db, scope.user, "mapping.propose", "source_mapping", m.id,
          {"source_id": row.id, "broker": broker.code, "application": row.application_name}, client_ip(request))
    db.refresh(m)
    return ser.source_mapping(m)


def _get_mapping(db: Session, scope: AccessScope, mapping_id: int) -> SourceMapping:
    m = db.get(SourceMapping, mapping_id)
    if m is None:
        raise NotFound("Mapping")
    scope.require_broker(m.broker_id, "Mapping")
    return m


@router.put("/mappings/{mapping_id}")
def update_mapping(mapping_id: int, body: SourceMappingUpdate, request: Request,
                   scope: AccessScope = Depends(require_perm(P_MAPPING_WRITE)), db: Session = Depends(get_db)):
    m = _get_mapping(db, scope, mapping_id)
    if m.status != MappingStatus.PENDING:
        raise Conflict(f"Only PENDING mappings can be edited (this one is {m.status})")
    if body.broker_id is not None:
        if db.get(Broker, body.broker_id) is None:
            raise BadRequest("Broker does not exist")
        scope.require_broker(body.broker_id, "Broker")
        m.broker_id = body.broker_id
    if body.notes is not None:
        m.notes = body.notes
    if body.status == MappingStatus.REJECTED:
        m.status = MappingStatus.REJECTED
        src = db.get(SourceInvestigation, m.source_investigation_id)
        if src is not None and src.mapping_status == MappingStatus.PENDING:
            src.mapping_status = MappingStatus.UNMAPPED
    m.updated_by = scope.user.username
    m.updated_at = utcnow()
    db.flush()
    audit(db, scope.user, "mapping.update", "source_mapping", m.id, body.model_dump(exclude_unset=True),
          client_ip(request))
    db.refresh(m)
    return ser.source_mapping(m)


@router.post("/mappings/{mapping_id}/confirm")
def confirm_mapping(mapping_id: int, body: SourceMappingConfirm, request: Request,
                    scope: AccessScope = Depends(require_perm(P_MAPPING_CONFIRM)), db: Session = Depends(get_db)):
    m = _get_mapping(db, scope, mapping_id)
    if m.status != MappingStatus.PENDING:
        raise Conflict(f"Mapping is already {m.status}")
    src = db.get(SourceInvestigation, m.source_investigation_id)
    now = utcnow()
    db.query(SourceMapping).filter(
        SourceMapping.source_investigation_id == src.id, SourceMapping.id != m.id,
        SourceMapping.status.in_([MappingStatus.CONFIRMED, MappingStatus.PENDING]),
    ).update({"status": MappingStatus.REJECTED, "updated_by": scope.user.username, "updated_at": now},
             synchronize_session=False)
    m.status = MappingStatus.CONFIRMED
    m.confirmed_by = scope.user.username
    m.confirmed_at = now
    if body.notes:
        m.notes = body.notes
    src.broker_id = m.broker_id
    src.mapping_status = MappingStatus.CONFIRMED
    if src.host_id:
        host = db.get(Host, src.host_id)
        if host is not None:
            if host.broker_id is None:
                host.broker_id = m.broker_id
                host.mapping_status = MappingStatus.CONFIRMED
            elif host.broker_id != m.broker_id:
                host.mapping_status = MappingStatus.CONFLICTING
    created_rule = None
    if body.create_broker_source:
        broker_field = (src.field_resolution or {}).get("broker")
        ident_field = broker_field.get("field") if isinstance(broker_field, dict) and src.broker_value else None
        ident_value = src.broker_value if ident_field else None
        exists = db.query(BrokerSource).filter(
            BrokerSource.broker_id == m.broker_id, BrokerSource.index_pattern == src.index_pattern,
            BrokerSource.identity_field.is_(ident_field) if ident_field is None else BrokerSource.identity_field == ident_field,
            BrokerSource.identity_value.is_(ident_value) if ident_value is None else BrokerSource.identity_value == ident_value,
        ).first()
        if exists is None:
            created_rule = BrokerSource(broker_id=m.broker_id, index_pattern=src.index_pattern,
                                        identity_field=ident_field, identity_value=ident_value,
                                        description=f"Created from confirmed mapping #{m.id} by {scope.user.username}")
            db.add(created_rule)
    db.flush()
    recompute_identification(db, None if created_rule else [src])
    audit(db, scope.user, "mapping.confirm", "source_mapping", m.id,
          {"source_id": src.id, "broker_id": m.broker_id, "application": src.application_name,
           "hostname": src.hostname, "broker_source_created": created_rule is not None}, client_ip(request))
    db.refresh(m)
    return ser.source_mapping(m)
