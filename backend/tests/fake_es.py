"""MOCK Elasticsearch for automated tests ONLY.

This is NOT a real Elasticsearch integration. It evaluates the subset of the query DSL
the platform generates (bool/filter/should, range, term, match_phrase,
simple_query_string, composite aggregations with missing_bucket, min/max/filter/terms/
top_hits sub-aggregations, sort, search_after, msearch) over in-memory documents, so the
investigation and heartbeat logic can be tested deterministically. Real-cluster
verification must be done on the server (see docs/ELASTICSEARCH_INTEGRATION.md).
"""
from __future__ import annotations

import copy
import fnmatch
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.integrations.elasticsearch.client import ElasticsearchQueryError, ElasticsearchUnavailable
from app.integrations.elasticsearch.fields import get_path, parse_es_time

_TOKEN = re.compile(r"[a-z0-9_]+")


def _tokens(s: str) -> list[str]:
    return _TOKEN.findall(str(s).lower())


class FakeIndex:
    def __init__(self, name: str, properties: dict, docs: list[dict] | None = None):
        self.name = name
        self.properties = properties
        self.docs: list[dict] = []
        for d in docs or []:
            self.add(d)

    def add(self, doc: dict) -> None:
        self.docs.append({"_id": f"{self.name}-{len(self.docs)}", "_source": doc, "_seq": len(self.docs)})


class FakeElasticsearch:
    def __init__(self):
        self.indices: dict[str, FakeIndex] = {}
        self.available = True
        self.calls: list[tuple[str, Any]] = []
        self.fail_queries = False

    # ---------------------------------------------------------- helpers
    def add_index(self, name: str, properties: dict, docs: list[dict] | None = None) -> FakeIndex:
        idx = FakeIndex(name, properties, docs)
        self.indices[name] = idx
        return idx

    def _check(self):
        if not self.available:
            raise ElasticsearchUnavailable("Elasticsearch unreachable: ConnectionError (mock)")

    def _match(self, pattern: str) -> list[FakeIndex]:
        out = []
        for part in pattern.split(","):
            for name, idx in self.indices.items():
                if fnmatch.fnmatchcase(name, part) and idx not in out:
                    out.append(idx)
        return out

    # ------------------------------------------------------- gateway API
    def info(self) -> dict:
        self.calls.append(("info", None))
        self._check()
        return {"cluster_name": "mock-cluster", "version": {"number": "7.14.0"}}

    def cat_indices(self, pattern: str = "*") -> list[dict]:
        self.calls.append(("cat_indices", pattern))
        self._check()
        return [{"index": i.name, "health": "green", "status": "open", "pri": "1", "rep": "0",
                 "docs.count": str(len(i.docs)), "store.size": str(len(i.docs) * 500),
                 "creation.date": "1762905600000"} for i in self._match(pattern)]

    def get_mapping(self, index: str) -> dict:
        self.calls.append(("get_mapping", index))
        self._check()
        return {i.name: {"mappings": {"properties": copy.deepcopy(i.properties)}} for i in self._match(index)}

    def msearch(self, searches):
        self.calls.append(("msearch", len(searches)))
        return [self.search(i, b) for i, b in searches]

    def search(self, index: str, body: dict, timeout_seconds: int | None = None) -> dict:
        self.calls.append(("search", (index, copy.deepcopy(body))))
        self._check()
        if len(index) > 4000:   # like the real cluster: the index list is part of the URL line (max 4096 bytes)
            raise ElasticsearchQueryError("Elasticsearch rejected request (400): too_long_frame_exception")
        if self.fail_queries:
            raise ElasticsearchQueryError("Elasticsearch rejected request (400): mock failure")
        targets = self._match(index)
        docs = []
        for idx in targets:
            for d in idx.docs:
                if self._eval(d["_source"], body.get("query")):
                    docs.append((idx, d))
        resp: dict[str, Any] = {"_shards": {"total": len(targets), "successful": len(targets), "failed": 0},
                                "hits": {"total": {"value": len(docs), "relation": "eq"}, "hits": []}}
        sort = body.get("sort")
        if sort:
            docs = self._sorted(docs, sort)
        if "search_after" in body and sort:
            sa = body["search_after"]
            docs = [x for x in docs if tuple(self._sort_key(x, sort)) < tuple(sa)]
        size = body.get("size", 10)
        resp["hits"]["hits"] = [self._hit(idx, d, sort, body.get("_source")) for idx, d in docs[:size]]
        if "aggs" in body:
            resp["aggregations"] = self._aggs(body["aggs"], docs)
        return resp

    # ----------------------------------------------------- query eval
    def _value(self, src: dict, field: str):
        v = get_path(src, field)
        if v is None and field.endswith(".keyword"):
            v = get_path(src, field[: -len(".keyword")])
        return v

    def _eval(self, src: dict, q: dict | None) -> bool:
        if not q:
            return True
        (kind, spec), = q.items()
        if kind == "bool":
            for f in spec.get("filter", []) + spec.get("must", []):
                if not self._eval(src, f):
                    return False
            for f in spec.get("must_not", []):
                if self._eval(src, f):
                    return False
            should = spec.get("should", [])
            if should:
                n = sum(1 for s in should if self._eval(src, s))
                if n < spec.get("minimum_should_match", 1):
                    return False
            return True
        if kind == "range":
            (field, r), = spec.items()
            v = parse_es_time(self._value(src, field))
            if v is None:
                return False
            if "gte" in r and v < parse_es_time(r["gte"]):
                return False
            if "lte" in r and v > parse_es_time(r["lte"]):
                return False
            return True
        if kind == "term":
            (field, value), = spec.items()
            v = self._value(src, field)
            vals = v if isinstance(v, list) else [v]
            return any(x is not None and str(x) == str(value) for x in vals)
        if kind == "match_phrase":
            (field, phrase), = spec.items()
            v = self._value(src, field)
            if v is None:
                return False
            t, p = _tokens(v), _tokens(phrase)
            return any(t[i:i + len(p)] == p for i in range(len(t) - len(p) + 1)) if p else False
        if kind == "wildcard":
            (field, spec2), = spec.items()
            pat = spec2["value"] if isinstance(spec2, dict) else spec2
            ci = isinstance(spec2, dict) and spec2.get("case_insensitive")
            v = self._value(src, field)
            if v is None:
                return False
            import fnmatch
            return fnmatch.fnmatchcase(str(v).lower() if ci else str(v), pat.lower() if ci else pat)
        if kind == "simple_query_string":
            words = _tokens(spec["query"])
            hay = " ".join(" ".join(_tokens(self._value(src, f) or "")) for f in spec["fields"])
            return all(w in hay.split() for w in words)
        raise NotImplementedError(f"mock ES does not support query '{kind}'")

    def _sort_key(self, item, sort):
        idx, d = item
        key = []
        for s in sort:
            (field, spec), = s.items()
            if field == "_doc":
                key.append(d["_seq"])
            else:
                t = parse_es_time(self._value(d["_source"], field))
                key.append(int(t.timestamp() * 1000) if t else -1)
        return key

    def _sorted(self, docs, sort):
        desc = []
        for s in sort:
            (_, spec), = s.items()
            desc.append((spec if isinstance(spec, str) else spec.get("order", "asc")) == "desc")
        return sorted(docs, key=lambda x: self._sort_key(x, sort), reverse=desc[0])

    def _hit(self, idx, d, sort, source_filter):
        src = d["_source"]
        if isinstance(source_filter, list):
            src = {k: v for k, v in src.items() if any(k == f or f.startswith(k + ".") or k.startswith(f + ".")
                                                         for f in source_filter)}
        hit = {"_index": idx.name, "_id": d["_id"], "_source": copy.deepcopy(src)}
        if sort:
            hit["sort"] = self._sort_key((idx, d), sort)
        return hit

    # ---------------------------------------------------------- aggs
    def _aggs(self, aggs: dict, docs) -> dict:
        out = {}
        for name, spec in aggs.items():
            sub = spec.get("aggs")
            if "composite" in spec:
                out[name] = self._composite(spec["composite"], docs, sub or {})
            elif "min" in spec or "max" in spec:
                kind = "min" if "min" in spec else "max"
                vals = [parse_es_time(self._value(d["_source"], spec[kind]["field"])) for _, d in docs]
                vals = [v for v in vals if v]
                if vals:
                    v = min(vals) if kind == "min" else max(vals)
                    out[name] = {"value": v.timestamp() * 1000,
                                 "value_as_string": v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")}
                else:
                    out[name] = {"value": None}
            elif "avg" in spec:
                vals = []
                for _, d in docs:
                    v = self._value(d["_source"], spec["avg"]["field"])
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        vals.append(float(v))
                out[name] = {"value": sum(vals) / len(vals) if vals else None}
            elif "filter" in spec:
                kept = [(i, d) for i, d in docs if self._eval(d["_source"], spec["filter"])]
                out[name] = {"doc_count": len(kept), **(self._aggs(sub, kept) if sub else {})}
            elif "terms" in spec:
                counts: dict = {}
                for _, d in docs:
                    v = self._value(d["_source"], spec["terms"]["field"])
                    for x in (v if isinstance(v, list) else [v]):
                        if x is not None:
                            counts[x] = counts.get(x, 0) + 1
                buckets = sorted(counts.items(), key=lambda kv: -kv[1])[: spec["terms"].get("size", 10)]
                field = spec["terms"]["field"]

                def _in(d, k, field=field):
                    v = self._value(d["_source"], field)
                    return k in v if isinstance(v, list) else v == k
                out[name] = {"buckets": [{"key": k, "doc_count": c,
                                          **(self._aggs(sub, [p for p in docs if _in(p[1], k)]) if sub else {})}
                                         for k, c in buckets]}
            elif "date_histogram" in spec:
                out[name] = self._date_histogram(spec["date_histogram"], docs, sub or {})
            elif "top_hits" in spec:
                th = spec["top_hits"]
                ordered = self._sorted(docs, th.get("sort", [])) if th.get("sort") else docs
                out[name] = {"hits": {"hits": [self._hit(i, d, None, th.get("_source"))
                                               for i, d in ordered[: th.get("size", 3)]]}}
            else:
                raise NotImplementedError(f"mock ES does not support aggregation {list(spec)}")
        return out

    def _date_histogram(self, spec, docs, sub):
        """fixed_interval 1h/1d, time_zone, min_doc_count 0 + extended_bounds (as used by history)."""
        from zoneinfo import ZoneInfo

        step = {"1m": timedelta(minutes=1), "1h": timedelta(hours=1), "1d": timedelta(days=1)}[spec["fixed_interval"]]
        tz = ZoneInfo(spec.get("time_zone", "UTC"))

        def floor(t: datetime) -> datetime:
            loc = t.astimezone(tz)
            loc = loc.replace(second=0, microsecond=0) if step == timedelta(minutes=1) else \
                loc.replace(minute=0, second=0, microsecond=0)
            if step == timedelta(days=1):
                loc = loc.replace(hour=0)
            return loc.astimezone(timezone.utc)

        groups: dict = {}
        for pair in docs:
            t = parse_es_time(self._value(pair[1]["_source"], spec["field"]))
            if t is not None:
                groups.setdefault(floor(t), []).append(pair)
        keys = set(groups)
        eb = spec.get("extended_bounds")
        if eb and spec.get("min_doc_count", 1) == 0:
            k = floor(datetime.fromtimestamp(eb["min"] / 1000, tz=timezone.utc))
            end = datetime.fromtimestamp(eb["max"] / 1000, tz=timezone.utc)
            while k <= end:
                keys.add(k)
                k = floor(k + step + timedelta(hours=2)) if step == timedelta(days=1) else k + step
        buckets = []
        for k in sorted(keys):
            b = {"key": int(k.timestamp() * 1000), "key_as_string": k.isoformat().replace("+00:00", "Z"),
                 "doc_count": len(groups.get(k, []))}
            b.update(self._aggs(sub, groups.get(k, [])) if sub else {})
            buckets.append(b)
        return {"buckets": buckets}

    def _composite(self, spec, docs, sub):
        groups: dict[tuple, list] = {}
        names = []
        for src in spec["sources"]:
            (name, s), = src.items()
            names.append((name, s["terms"]["field"], s["terms"].get("missing_bucket", False)))
        for idx, d in docs:
            key = []
            skip = False
            for name, field, missing in names:
                v = idx.name if field == "_index" else self._value(d["_source"], field)
                if isinstance(v, list):
                    v = v[0] if v else None
                if v is None and not missing:
                    skip = True
                    break
                key.append(v)
            if not skip:
                groups.setdefault(tuple(key), []).append((idx, d))
        ordered = sorted(groups.items(), key=lambda kv: tuple("" if x is None else str(x) for x in kv[0]))
        after = spec.get("after")
        if after:
            after_t = tuple("" if after.get(n) is None else str(after.get(n)) for n, _, _ in names)
            ordered = [kv for kv in ordered if tuple("" if x is None else str(x) for x in kv[0]) > after_t]
        page = ordered[: spec.get("size", 10)]
        buckets = []
        for key, items in page:
            b = {"key": {n: k for (n, _, _), k in zip(names, key)}, "doc_count": len(items)}
            b.update(self._aggs(sub, items))
            buckets.append(b)
        res = {"buckets": buckets}
        if buckets:
            res["after_key"] = buckets[-1]["key"]
        return res


# ------------------------------------------------------------- fixtures
FILEBEAT_SERILOG_PROPS = {
    "@timestamp": {"type": "date"},
    "message": {"type": "text"},
    "messageTemplate": {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 256}}},
    "level": {"type": "keyword"},
    "fields": {"properties": {
        "Application": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
        "Broker": {"type": "keyword"},
        "Environment": {"type": "keyword"},
    }},
    "host": {"properties": {"name": {"type": "keyword"}, "hostname": {"type": "keyword"}, "ip": {"type": "ip"},
                            "os": {"properties": {"name": {"type": "keyword"}}}}},
    "agent": {"properties": {"name": {"type": "keyword"}, "type": {"type": "keyword"}, "id": {"type": "keyword"},
                             "version": {"type": "keyword"}}},
    "log": {"properties": {"file": {"properties": {"path": {"type": "keyword"}}}}},
}

FLAT_PROPS = {  # different shipper: no broker field, flat names
    "timestamp": {"type": "date"},
    "application": {"type": "keyword"},
    "hostname": {"type": "keyword"},
    "message": {"type": "text"},
    "log": {"properties": {"level": {"type": "keyword"}}},
}

NO_TS_PROPS = {"message": {"type": "text"}, "application": {"type": "keyword"}}


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def serilog_doc(ts: datetime, app: str, host: str | None, broker: str | None, message: str,
                ip: str | None = "10.20.1.15", env: str | None = "production", level: str = "Information") -> dict:
    doc: dict = {"@timestamp": iso(ts), "message": message, "messageTemplate": message, "level": level,
                 "fields": {"Application": app}, "agent": {"type": "filebeat", "version": "7.14.0", "id": "agent-1"},
                 "log": {"file": {"path": f"/var/log/{app}/{app}.log"}}}
    if broker is not None:
        doc["fields"]["Broker"] = broker
    if env is not None:
        doc["fields"]["Environment"] = env
    if host is not None:
        doc["host"] = {"name": host, "hostname": host, "ip": [ip] if ip else [], "os": {"name": "Ubuntu"}}
        doc["agent"]["name"] = host
    return doc
