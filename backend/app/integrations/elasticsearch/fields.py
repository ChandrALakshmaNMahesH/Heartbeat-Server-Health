"""Mapping inspection and field-role resolution.

Elasticsearch indices from different shippers (Filebeat, Serilog sink, Logstash,
custom) name the same concept differently. We never assume a structure: we flatten
the real mapping of each index and pick, per *role*, the first candidate field that
actually exists. Administrators can override any role per broker source or globally.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

AGGREGATABLE_TYPES = {
    "keyword", "constant_keyword", "ip", "long", "integer", "short", "byte", "date", "date_nanos",
    "boolean", "double", "float", "wildcard",
}

ROLE_CANDIDATES: dict[str, list[str]] = {
    "application": [
        "fields.Application", "fields.application", "Properties.Application", "application", "Application",
        "app", "app.name", "labels.application", "service.name",
    ],
    "broker": ["fields.Broker", "fields.broker", "Properties.Broker", "broker", "Broker", "labels.broker"],
    "environment": [
        "fields.Environment", "fields.environment", "Properties.Environment", "environment",
        "service.environment", "labels.environment",
    ],
    "hostname": ["host.name", "host.hostname", "host", "hostname", "beat.hostname", "agent.hostname",
                 "fields.MachineName", "Properties.MachineName"],
    "host_ip": ["host.ip", "fields.HostIp"],
    "agent_name": ["agent.name", "agent.hostname", "beat.name"],
    "agent_type": ["agent.type"],
    "agent_id": ["agent.id"],
    "agent_version": ["agent.version", "beat.version"],
    "os_name": ["host.os.name", "host.os.platform"],
    "service": ["service.name", "service.type"],
    "log_path": ["log.file.path", "source"],
    "container": ["container.name", "container.id"],
    "level": ["level", "log.level", "Level", "fields.Level", "severity"],
    "message": ["message", "RenderedMessage", "log.message"],
    "message_template": ["messageTemplate", "MessageTemplate"],
    "timestamp": ["@timestamp", "timestamp", "Timestamp"],
}

GROUPING_ROLES = ("application", "hostname", "broker", "environment")


@dataclass(frozen=True)
class FieldInfo:
    field: str
    type: str
    agg_field: str | None  # aggregatable path (field itself or its .keyword sub-field)


def flatten_properties(properties: dict, prefix: str = "") -> dict[str, FieldInfo]:
    out: dict[str, FieldInfo] = {}
    for name, spec in (properties or {}).items():
        path = f"{prefix}{name}"
        if "properties" in spec:
            out.update(flatten_properties(spec["properties"], f"{path}."))
            continue
        ftype = spec.get("type", "object")
        agg = path if ftype in AGGREGATABLE_TYPES else None
        if agg is None:
            for sub_name, sub in (spec.get("fields") or {}).items():
                if sub.get("type") in AGGREGATABLE_TYPES:
                    agg = f"{path}.{sub_name}"
                    break
        out[path] = FieldInfo(path, ftype, agg)
    return out


def extract_index_properties(index_mapping: dict) -> dict:
    """Handle ES7 typeless mappings and legacy single-type mappings."""
    mappings = index_mapping.get("mappings", {}) or {}
    if "properties" in mappings:
        return mappings["properties"]
    for value in mappings.values():  # legacy {"_doc": {"properties": ...}}
        if isinstance(value, dict) and "properties" in value:
            return value["properties"]
    return {}


def flatten_mapping_response(resp: dict) -> dict[str, dict[str, FieldInfo]]:
    return {index: flatten_properties(extract_index_properties(m)) for index, m in resp.items()}


def resolve_roles(
    flat: dict[str, FieldInfo], overrides: dict[str, str] | None = None, default_timestamp: str = "@timestamp"
) -> dict[str, FieldInfo | None]:
    overrides = {k: v for k, v in (overrides or {}).items() if v}
    resolved: dict[str, FieldInfo | None] = {}
    for role, candidates in ROLE_CANDIDATES.items():
        order = list(candidates)
        if role == "timestamp" and default_timestamp not in order:
            order.insert(0, default_timestamp)
        if role in overrides:
            order = [overrides[role]]
        resolved[role] = next((flat[c] for c in order if c in flat), None)
    ts = resolved.get("timestamp")
    if ts is not None and ts.type not in ("date", "date_nanos"):
        resolved["timestamp"] = None  # cannot time-bound queries on a non-date field
    return resolved


def resolution_summary(resolved: dict[str, FieldInfo | None]) -> dict[str, Any]:
    return {role: (asdict(info) if info else None) for role, info in resolved.items()}


def resolution_signature(resolved: dict[str, FieldInfo | None]) -> tuple:
    return tuple(sorted((r, i.field, i.agg_field) for r, i in resolved.items() if i))


_DATE_SUFFIX = re.compile(
    r"([-_.])(\d{4}[-_.]\d{2}[-_.]\d{2}|\d{4}[-_.]\d{2}|\d{8}|\d{4}\.w\d{2}|\d{6})$"
)
_ROLLOVER_SUFFIX = re.compile(r"-\d{6}$")


def derive_index_pattern(index_name: str) -> str:
    """logs-kedia-2026.11.12 -> logs-kedia-* ; filebeat-7.14.0-2026.11.12-000001 -> filebeat-7.14.0-*"""
    name = _ROLLOVER_SUFFIX.sub("", index_name)
    m = _DATE_SUFFIX.search(name)
    if m:
        return name[: m.start()] + m.group(1) + "*"
    if name != index_name:
        return name + "-*"
    return index_name


def get_path(source: dict, path: str) -> Any:
    """Read 'a.b.c' from a document that may use nested objects or literal dotted keys."""
    if not isinstance(source, dict):
        return None
    if path in source:
        return source[path]
    head, _, rest = path.partition(".")
    if rest and head in source:
        return get_path(source[head], rest)
    # try longer literal prefixes e.g. {"fields.Application": ...} handled above; {"host": {"os.name": ..}}
    parts = path.split(".")
    for i in range(len(parts) - 1, 0, -1):
        key = ".".join(parts[:i])
        if key in source:
            return get_path(source[key], ".".join(parts[i:]))
    return None


def first_scalar(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def as_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def parse_es_time(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
    s = str(value).strip()
    if not s:
        return None
    if s.isdigit():
        return datetime.fromtimestamp(int(s) / 1000.0, tz=timezone.utc)
    s = s.replace("Z", "+00:00")
    # trim nanoseconds to microseconds
    m = re.match(r"^(.*\.\d{6})\d+(.*)$", s)
    if m:
        s = m.group(1) + m.group(2)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def time_range_filter(field: str, start: datetime, end: datetime) -> dict:
    return {"range": {field: {"gte": iso(start), "lte": iso(end), "format": "strict_date_optional_time"}}}


def heartbeat_query(resolved: dict[str, FieldInfo | None], messages: list[str]) -> dict | None:
    """Build a query matching heartbeat documents on message / messageTemplate fields."""
    should: list[dict] = []
    for role in ("message", "message_template"):
        info = resolved.get(role)
        if not info:
            continue
        for msg in messages:
            if info.type == "text":
                should.append({"match_phrase": {info.field: msg}})
            elif info.agg_field:
                should.append({"term": {info.agg_field: msg}})
    if not should:
        return None
    return {"bool": {"should": should, "minimum_should_match": 1}}


_SENSITIVE_KEY = re.compile(r"(password|passwd|secret|token|api[_-]?key|authorization|credential|cookie)", re.I)


def sanitize_document(doc: Any, max_chars: int = 8000, _depth: int = 0) -> Any:
    """Redact sensitive keys and bound size before persisting/returning a sample document."""
    if _depth > 8:
        return "…"
    if isinstance(doc, dict):
        out = {}
        for k, v in doc.items():
            out[k] = "***REDACTED***" if _SENSITIVE_KEY.search(str(k)) else sanitize_document(v, max_chars, _depth + 1)
        return out
    if isinstance(doc, list):
        return [sanitize_document(v, max_chars, _depth + 1) for v in doc[:50]]
    if isinstance(doc, str) and len(doc) > max_chars:
        return doc[:max_chars] + f"… [truncated {len(doc) - max_chars} chars]"
    return doc
