"""Elasticsearch log-source analysis (read-only, time-bounded).

For every concrete index matching a pattern we:
  1. read its real mapping and resolve field roles (application, host, broker, ...);
  2. group indices that share the same resolution so one query covers them;
  3. run a *time-bounded* composite aggregation keyed by
     (_index, application, hostname, broker, environment [+ identity fields]),
     collecting min/max timestamp, heartbeat count, levels, IPs, agents and one sample.

Indices without a usable date timestamp field are reported but never scanned, so the
analysis cannot degrade into an unbounded full-index scan.
"""
from __future__ import annotations

import fnmatch
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.integrations.elasticsearch.client import ESGateway
from app.integrations.elasticsearch.fields import (
    GROUPING_ROLES,
    FieldInfo,
    as_list,
    derive_index_pattern,
    first_scalar,
    flatten_mapping_response,
    get_path,
    heartbeat_query,
    parse_es_time,
    resolution_signature,
    resolution_summary,
    resolve_roles,
    sanitize_document,
    time_range_filter,
)

logger = logging.getLogger(__name__)

COMPOSITE_PAGE = 250


@dataclass
class SourceObservation:
    index_name: str
    index_pattern: str
    application_name: str | None
    hostname: str | None
    broker_value: str | None
    environment: str | None
    identity_values: dict[str, str | None] = field(default_factory=dict)
    host_ips: list[str] = field(default_factory=list)
    agent_names: list[str] = field(default_factory=list)
    agent_name: str | None = None
    agent_type: str | None = None
    agent_id: str | None = None
    agent_version: str | None = None
    os_name: str | None = None
    service_name: str | None = None
    log_path: str | None = None
    container: str | None = None
    levels: dict[str, int] = field(default_factory=dict)
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    doc_count: int = 0
    heartbeat_count: int | None = None
    sample: dict | None = None
    field_resolution: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScanResult:
    observations: list[SourceObservation] = field(default_factory=list)
    indices_matched: list[str] = field(default_factory=list)
    indices_scanned: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    truncated: bool = False


def _str(v: Any) -> str | None:
    v = first_scalar(v)
    if v is None or v == "":
        return None
    return str(v)


class SourceAnalyzer:
    def __init__(
        self,
        es: ESGateway,
        heartbeat_messages: list[str],
        default_timestamp_field: str = "@timestamp",
        global_overrides: dict[str, str] | None = None,
        max_buckets: int = 5000,
        exclude_hidden: bool = True,
        sample_max_chars: int = 8000,
    ):
        self.es = es
        self.heartbeat_messages = [m for m in heartbeat_messages if m] or ["HeartBeat : OK"]
        self.default_ts = default_timestamp_field
        self.global_overrides = global_overrides or {}
        self.max_buckets = max_buckets
        self.exclude_hidden = exclude_hidden
        self.sample_max_chars = sample_max_chars
        self.exclude_globs: list[str] = []  # e.g. metricbeat-* : never scanned by discovery

    # ------------------------------------------------------------ mappings
    def index_mappings(self, pattern: str) -> dict[str, dict[str, FieldInfo]]:
        flat = flatten_mapping_response(self.es.get_mapping(pattern))
        if self.exclude_hidden and not pattern.startswith("."):
            flat = {i: f for i, f in flat.items() if not i.startswith(".")}
        if self.exclude_globs:
            flat = {i: f for i, f in flat.items()
                    if not any(fnmatch.fnmatchcase(i, g) for g in self.exclude_globs)}
        return flat

    def overrides_for(self, index: str, source_overrides: list[tuple[str, dict[str, str]]]) -> dict[str, str]:
        merged = dict(self.global_overrides)
        for pattern, ov in source_overrides:
            if fnmatch.fnmatchcase(index, pattern):
                merged.update({k: v for k, v in ov.items() if v})
        return merged

    # ---------------------------------------------------------------- scan
    def scan(
        self,
        pattern: str,
        start: datetime,
        end: datetime,
        identity_fields: set[str] | None = None,
        source_overrides: list[tuple[str, dict[str, str]]] | None = None,
    ) -> ScanResult:
        result = ScanResult()
        mappings = self.index_mappings(pattern)
        result.indices_matched = sorted(mappings)
        groups: dict[tuple, dict[str, Any]] = {}
        for index, flat in mappings.items():
            resolved = resolve_roles(flat, self.overrides_for(index, source_overrides or []), self.default_ts)
            if resolved.get("timestamp") is None:
                result.warnings.append(
                    f"{index}: no date timestamp field found ({self.default_ts} or candidates); index not scanned"
                )
                continue
            id_fields = tuple(
                sorted(
                    (f, flat[f].agg_field)
                    for f in (identity_fields or set())
                    if f in flat and flat[f].agg_field
                    and not (resolved.get("broker") and resolved["broker"].field == f)
                )
            )
            sig = (resolution_signature(resolved), id_fields)
            g = groups.setdefault(sig, {"indices": [], "resolved": resolved, "flat": flat, "id_fields": id_fields})
            g["indices"].append(index)

        budget = self.max_buckets
        for g in groups.values():
            if budget <= 0:
                result.truncated = True
                result.warnings.append("Bucket budget exhausted; narrow the index pattern or time window")
                break
            obs, used, truncated = self._scan_group(g["indices"], g["resolved"], g["id_fields"], start, end, budget)
            budget -= used
            result.observations.extend(obs)
            result.indices_scanned.extend(g["indices"])
            for role in GROUPING_ROLES:
                info = g["resolved"].get(role)
                if info and not info.agg_field:
                    result.warnings.append(
                        f"{','.join(g['indices'][:3])}: {role} field '{info.field}' is not aggregatable "
                        "(text without keyword sub-field); values taken as unavailable"
                    )
            if truncated:
                result.truncated = True
        return result

    def _scan_group(
        self,
        indices: list[str],
        resolved: dict[str, FieldInfo | None],
        id_fields: tuple[tuple[str, str], ...],
        start: datetime,
        end: datetime,
        budget: int,
    ) -> tuple[list[SourceObservation], int, bool]:
        ts = resolved["timestamp"]
        assert ts is not None
        sources: list[dict] = [{"index": {"terms": {"field": "_index"}}}]
        for role in GROUPING_ROLES:
            info = resolved.get(role)
            if info and info.agg_field:
                sources.append({role: {"terms": {"field": info.agg_field, "missing_bucket": True}}})
        for i, (_f, agg_path) in enumerate(id_fields):
            sources.append({f"id{i}": {"terms": {"field": agg_path, "missing_bucket": True}}})

        aggs: dict[str, Any] = {
            "first": {"min": {"field": ts.field}},
            "last": {"max": {"field": ts.field}},
            "sample": {"top_hits": {"size": 1, "sort": [{ts.field: {"order": "desc"}}]}},
        }
        hbq = heartbeat_query(resolved, self.heartbeat_messages)
        if hbq:
            aggs["hb"] = {"filter": hbq}
        for role, name, size in (("level", "levels", 10), ("host_ip", "ips", 10), ("agent_name", "agents", 5)):
            info = resolved.get(role)
            if info and info.agg_field:
                aggs[name] = {"terms": {"field": info.agg_field, "size": size}}

        body: dict[str, Any] = {
            "size": 0,
            "track_total_hits": False,
            "query": {"bool": {"filter": [time_range_filter(ts.field, start, end)]}},
            "aggs": {"src": {"composite": {"size": min(COMPOSITE_PAGE, budget), "sources": sources}, "aggs": aggs}},
        }
        out: list[SourceObservation] = []
        used = 0
        truncated = False
        summary = resolution_summary(resolved)
        id_field_map = {f"id{i}": f for i, (f, _agg) in enumerate(id_fields)}
        # Elasticsearch refuses a request line longer than 4096 bytes, and the index names go into the URL
        # (7 days x many brokers of daily indices easily exceed it), so the indices are queried in chunks.
        for index_expr in chunk_indices(indices):
            body["aggs"]["src"]["composite"].pop("after", None)
            while True:
                resp = self.es.search(index_expr, body)
                comp = resp.get("aggregations", {}).get("src", {})
                buckets = comp.get("buckets", [])
                for b in buckets:
                    out.append(self._observation(b, resolved, id_field_map, summary, hbq is not None))
                used += len(buckets)
                after = comp.get("after_key")
                if used >= budget:
                    truncated = bool(after) and len(buckets) >= body["aggs"]["src"]["composite"]["size"]
                    return out, used, truncated or used > budget
                if not buckets or not after or len(buckets) < body["aggs"]["src"]["composite"]["size"]:
                    break
                body["aggs"]["src"]["composite"]["after"] = after
        return out, used, truncated

    def _observation(
        self,
        bucket: dict,
        resolved: dict[str, FieldInfo | None],
        id_field_map: dict[str, str],
        summary: dict,
        hb_enabled: bool,
    ) -> SourceObservation:
        key = bucket["key"]
        index = key["index"]
        hits = bucket.get("sample", {}).get("hits", {}).get("hits", [])
        sample_src = hits[0].get("_source", {}) if hits else {}

        def from_sample(role: str) -> Any:
            info = resolved.get(role)
            return get_path(sample_src, info.field) if info else None

        app = _str(key.get("application"))
        host = _str(key.get("hostname"))
        broker = _str(key.get("broker"))
        env = _str(key.get("environment"))
        # Roles whose field is not aggregatable stay None: a single sample cannot be
        # attributed to a whole bucket reliably, so we report them as unavailable.
        ips = [str(x["key"]) for x in bucket.get("ips", {}).get("buckets", [])] or [
            str(v) for v in as_list(from_sample("host_ip")) if v
        ]
        agents = [str(x["key"]) for x in bucket.get("agents", {}).get("buckets", [])]
        levels = {str(x["key"]): int(x["doc_count"]) for x in bucket.get("levels", {}).get("buckets", [])}
        doc_count = int(bucket.get("doc_count", 0))
        hb = int(bucket["hb"]["doc_count"]) if hb_enabled and "hb" in bucket else None
        first = parse_es_time(bucket.get("first", {}).get("value_as_string") or bucket.get("first", {}).get("value"))
        last = parse_es_time(bucket.get("last", {}).get("value_as_string") or bucket.get("last", {}).get("value"))
        sample = None
        if hits:
            sample = {
                "_index": hits[0].get("_index"),
                "_id": hits[0].get("_id"),
                "_source": sanitize_document(sample_src, self.sample_max_chars),
            }
        return SourceObservation(
            index_name=index,
            index_pattern=derive_index_pattern(index),
            application_name=app,
            hostname=host,
            broker_value=broker,
            environment=env,
            identity_values={f: _str(key.get(k)) for k, f in id_field_map.items()},
            host_ips=ips,
            agent_names=agents or ([a] if (a := _str(from_sample("agent_name"))) else []),
            agent_name=agents[0] if agents else _str(from_sample("agent_name")),
            agent_type=_str(from_sample("agent_type")),
            agent_id=_str(from_sample("agent_id")),
            agent_version=_str(from_sample("agent_version")),
            os_name=_str(from_sample("os_name")),
            service_name=_str(from_sample("service")),
            log_path=_str(from_sample("log_path")),
            container=_str(from_sample("container")),
            levels=levels,
            first_seen=first,
            last_seen=last,
            doc_count=doc_count,
            heartbeat_count=hb,
            sample=sample,
            field_resolution=summary,
        )


MAX_INDEX_EXPR = 2500   # bytes of comma-joined index names per request (Elasticsearch's URL line limit is 4096)


def chunk_indices(indices: list[str], limit: int = MAX_INDEX_EXPR) -> list[str]:
    """Comma-joined index expressions, each short enough for the request URL."""
    out: list[str] = []
    cur: list[str] = []
    size = 0
    for name in indices:
        add = len(name) + (1 if cur else 0)
        if cur and size + add > limit:
            out.append(",".join(cur))
            cur, size = [], 0
            add = len(name)
        cur.append(name)
        size += add
    if cur:
        out.append(",".join(cur))
    return out
