"""Standalone, read-only Elasticsearch log-source investigation report (Phase 1).

Runs WITHOUT the database, so it can be executed on the server before anything else is
installed or configured, to answer: which indices exist, which fields they carry, which
applications/hosts/brokers appear in them, and whether heartbeats are present.

    python -m app.cli.investigate --hours 24 --pattern '*' --out /tmp/es_investigation
    python -m app.cli.investigate --hours 24 --candidates OrdersStatus_Update,AT_Trades

Writes <out>.json (full data) and <out>.md (human-readable report). Nothing is written to
Elasticsearch. Credentials come from the same .env as the platform (ES_URL, ES_USERNAME...).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.core.config import get_settings
from app.integrations.elasticsearch.client import ElasticsearchGateway, ElasticsearchUnavailable
from app.integrations.elasticsearch.fields import flatten_mapping_response, resolution_summary, resolve_roles
from app.source_investigation.analyzer import SourceAnalyzer



def _d(v):
    return v.isoformat() if isinstance(v, datetime) else v


def run(pattern: str, hours: int, candidates: list[str], heartbeat: str) -> dict:
    s = get_settings()
    es = ElasticsearchGateway(s)
    info = es.info()
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=hours)
    indices = es.cat_indices(pattern)
    if s.es_exclude_hidden:
        indices = [i for i in indices if not i["index"].startswith(".")]
    mappings = flatten_mapping_response(es.get_mapping(pattern))
    index_rows = []
    for row in sorted(indices, key=lambda r: r["index"]):
        flat = mappings.get(row["index"], {})
        resolved = resolve_roles(flat, s.field_overrides, s.es_default_timestamp_field)
        index_rows.append({
            "index": row["index"], "docs": row.get("docs.count"), "size_bytes": row.get("store.size"),
            "health": row.get("health"), "field_count": len(flat),
            "resolved_roles": {k: v["field"] if v else None for k, v in resolution_summary(resolved).items()},
            "candidate_fields_present": sorted(f for f in flat if any(
                f == c or f.startswith(c + ".") for c in (
                    "host", "agent", "source", "log.file.path", "container", "service", "fields.Application",
                    "fields.Broker", "fields.Environment", "@timestamp", "message", "messageTemplate", "level"))),
        })
    analyzer = SourceAnalyzer(es, [heartbeat], s.es_default_timestamp_field, s.field_overrides,
                              s.es_max_composite_buckets, s.es_exclude_hidden, 2000)
    res = analyzer.scan(pattern, start, end)
    sources = []
    for o in res.observations:
        sources.append({k: _d(v) for k, v in o.__dict__.items() if k not in ("field_resolution",)})
    by_app = defaultdict(list)
    for src in sources:
        by_app[src["application_name"]].append(src)
    candidate_report = {}
    # No application names are built in: report the names given, or every observed one.
    for c in candidates or sorted(a for a in by_app if a):
        rows = by_app.get(c, [])
        candidate_report[c] = {
            "found": bool(rows),
            "indices": sorted({r["index_name"] for r in rows}),
            "hosts": sorted({r["hostname"] or "UNAVAILABLE" for r in rows}),
            "host_ips": sorted({ip for r in rows for ip in r["host_ips"]}),
            "broker_values": sorted({r["broker_value"] or "UNAVAILABLE" for r in rows}),
            "environments": sorted({r["environment"] or "UNAVAILABLE" for r in rows}),
            "first_seen": min((r["first_seen"] for r in rows if r["first_seen"]), default=None),
            "last_seen": max((r["last_seen"] for r in rows if r["last_seen"]), default=None),
            "heartbeat_docs": sum(r["heartbeat_count"] or 0 for r in rows),
            "multiple_sources": len(rows) > 1,
            "conflicting_broker_values": len({r["broker_value"] for r in rows if r["broker_value"]}) > 1,
        }
    return {
        "generated_at": end.isoformat(), "window": {"start": start.isoformat(), "end": end.isoformat()},
        "cluster": {"name": info.get("cluster_name"), "version": (info.get("version") or {}).get("number")},
        "pattern": pattern, "indices": index_rows, "sources": sources, "candidates": candidate_report,
        "warnings": res.warnings, "truncated": res.truncated,
    }


def to_markdown(r: dict) -> str:
    L = ["# Elasticsearch log-source investigation\n",
         f"- Generated: {r['generated_at']}", f"- Cluster: {r['cluster']['name']} (ES {r['cluster']['version']})",
         f"- Pattern: `{r['pattern']}`  Window: {r['window']['start']} → {r['window']['end']}", ""]
    L += ["## Indices", "", "| Index | Docs | App field | Host field | Broker field | Timestamp |", "|---|---|---|---|---|---|"]
    for i in r["indices"]:
        rr = i["resolved_roles"]
        L.append(f"| {i['index']} | {i['docs']} | {rr.get('application') or '—'} | {rr.get('hostname') or '—'} | "
                 f"{rr.get('broker') or '—'} | {rr.get('timestamp') or 'NONE (not scannable)'} |")
    L += ["", "## Application candidates", "",
          "| Application | Found | Indices | Hosts | IPs | Broker values | Heartbeat docs | Last seen | Notes |",
          "|---|---|---|---|---|---|---|---|---|"]
    for name, c in r["candidates"].items():
        notes = []
        if c["multiple_sources"]:
            notes.append("multiple sources")
        if c["conflicting_broker_values"]:
            notes.append("CONFLICTING broker values")
        L.append(f"| {name} | {'yes' if c['found'] else 'NOT FOUND in window'} | {', '.join(c['indices']) or '—'} | "
                 f"{', '.join(c['hosts']) or '—'} | {', '.join(c['host_ips']) or '—'} | {', '.join(c['broker_values']) or '—'} | "
                 f"{c['heartbeat_docs']} | {c['last_seen'] or '—'} | {'; '.join(notes)} |")
    L += ["", "## All observed sources", "",
          "| Index | Application | Host | IPs | Agent | Broker value | Env | Docs | Heartbeats | First | Last |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in sorted(r["sources"], key=lambda x: (x["index_name"], x["application_name"] or "")):
        L.append(f"| {s['index_name']} | {s['application_name'] or 'UNAVAILABLE'} | {s['hostname'] or 'UNAVAILABLE'} | "
                 f"{', '.join(s['host_ips']) or '—'} | {s['agent_name'] or '—'} | {s['broker_value'] or 'UNAVAILABLE'} | "
                 f"{s['environment'] or '—'} | {s['doc_count']} | {s['heartbeat_count'] if s['heartbeat_count'] is not None else 'n/a'} | "
                 f"{s['first_seen'] or '—'} | {s['last_seen'] or '—'} |")
    if r["warnings"]:
        L += ["", "## Warnings", ""] + [f"- {w}" for w in r["warnings"]]
    L += ["", "_Values marked UNAVAILABLE were not present in the documents; nothing was inferred._"]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pattern", default="*")
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--candidates", default="", help="comma-separated application names (default: all observed)")
    ap.add_argument("--heartbeat-message", default="HeartBeat : OK")
    ap.add_argument("--out", default="es_investigation")
    args = ap.parse_args(argv)
    if not 1 <= args.hours <= 720:
        print("--hours must be between 1 and 720", file=sys.stderr)
        return 2
    try:
        report = run(args.pattern, args.hours, [c.strip() for c in args.candidates.split(",") if c.strip()],
                     args.heartbeat_message)
    except ElasticsearchUnavailable as exc:
        print(f"Elasticsearch unavailable: {exc}", file=sys.stderr)
        return 3
    with open(args.out + ".json", "w") as fh:
        json.dump(report, fh, indent=2, default=str)
    with open(args.out + ".md", "w") as fh:
        fh.write(to_markdown(report))
    print(f"Wrote {args.out}.json and {args.out}.md "
          f"({len(report['indices'])} indices, {len(report['sources'])} sources)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
