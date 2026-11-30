"""Server Health: CPU, memory, disks, network, disk activity and uptime of servers, read from
the existing Prometheus (read-only). Works with windows_exporter and node_exporter.

* Servers are found automatically: every Prometheus target that exposes windows_exporter or
  node_exporter metrics.
* Which broker a server belongs to is decided by an administrator in Settings
  (`metrics.server_brokers`); it is never guessed.
* The browser only gets an opaque server id and a display name (exporter host name or a
  name given in Settings) - never the Prometheus target address / IP.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.integrations.prometheus.client import PromGateway
from app.services.settings_service import get_setting

RANGES = {"1h": (3600, 15), "6h": (6 * 3600, 90), "24h": (86400, 360), "7d": (7 * 86400, 2520)}  # seconds, step
CACHE_SECONDS = 10.0
DISCOVERY_WINDOW = "1d"   # a server that stopped reporting stays listed (as DOWN) for a day

WIN_NIC = 'nic!~"isatap.*|Teredo.*|6to4.*|Loopback.*"'
WIN_VOL = 'volume!~"HarddiskVolume.*"'
LNX_NIC = 'device!~"lo|veth.*|docker.*|br-.*|virbr.*|cni.*|flannel.*"'
LNX_FS = 'fstype!~"tmpfs|overlay|squashfs|devtmpfs|ramfs|nsfs|fuse.*|autofs|proc|sysfs"'

def _both(a: str, b: str, flt: str) -> str:
    """Errors in + out over the last hour (either counter may be missing)."""
    x = "sum by (instance) (increase(" + a + "{S," + flt + "}[1h]))"
    y = "sum by (instance) (increase(" + b + "{S," + flt + "}[1h]))"
    return f"(({x} + {y}) or {x} or {y})"


Q = {
    "windows": {
        "total": "(max by (instance) (windows_cs_physical_memory_bytes{S}) or max by (instance) (windows_memory_physical_total_bytes{S}))",
        "free": "(max by (instance) (windows_os_physical_memory_free_bytes{S}) or max by (instance) (windows_memory_physical_free_bytes{S}))",
        "cpu": '100 * (1 - avg by (instance) (rate(windows_cpu_time_total{S,mode="idle"}[W])))',
        "net_in": "sum by (instance) (rate(windows_net_bytes_received_total{S," + WIN_NIC + "}[W]))",
        "net_out": "sum by (instance) (rate(windows_net_bytes_sent_total{S," + WIN_NIC + "}[W]))",
        "disk_read": "sum by (instance) (rate(windows_logical_disk_read_bytes_total{S," + WIN_VOL + "}[W]))",
        "disk_write": "sum by (instance) (rate(windows_logical_disk_write_bytes_total{S," + WIN_VOL + "}[W]))",
        "boot": "(max by (instance) (windows_system_system_up_time{S}) or max by (instance) (windows_system_boot_time_timestamp_seconds{S}))",
        "cores": '(max by (instance) (windows_cs_logical_processors{S}) or count by (instance) (windows_cpu_time_total{S,mode="idle"}))',
        "procs": "max by (instance) (windows_os_processes{S})",
        "vol_size": "max by (instance, volume) (windows_logical_disk_size_bytes{S," + WIN_VOL + "})",
        "vol_free": "max by (instance, volume) (windows_logical_disk_free_bytes{S," + WIN_VOL + "})",
        "cpu_user": '100 * avg by (instance) (rate(windows_cpu_time_total{S,mode="user"}[W]))',
        "cpu_system": '100 * avg by (instance) (rate(windows_cpu_time_total{S,mode="privileged"}[W]))',
        "cached": "max by (instance) (windows_memory_cache_bytes{S})",
        "swap_total": "max by (instance) (windows_os_paging_limit_bytes{S})",
        "swap_free": "max by (instance) (windows_os_paging_free_bytes{S})",
        "threads": "max by (instance) (windows_system_threads{S})",
        "queue": "max by (instance) (windows_system_processor_queue_length{S})",
        "tcp": "sum by (instance) (windows_tcp_connections_established{S})",
        "iops_read": "sum by (instance) (rate(windows_logical_disk_reads_total{S," + WIN_VOL + "}[W]))",
        "iops_write": "sum by (instance) (rate(windows_logical_disk_writes_total{S," + WIN_VOL + "}[W]))",
        "vol_busy": "100 * (1 - max by (instance, volume) (rate(windows_logical_disk_idle_seconds_total{S," + WIN_VOL + "}[W])))",
        "net_errors": _both("windows_net_packets_received_errors_total", "windows_net_packets_outbound_errors_total", WIN_NIC),
        "link_speed": "max by (instance) (windows_net_current_bandwidth_bytes{S," + WIN_NIC + "})",
        "name": "windows_cs_hostname{S}", "name_label": "hostname",
        "os": "windows_os_info{S}", "os_label": "product",
        "find": "max by (instance, job) (last_over_time(windows_cs_physical_memory_bytes[" + DISCOVERY_WINDOW + "]) "
                "or last_over_time(windows_memory_physical_total_bytes[" + DISCOVERY_WINDOW + "]))",
    },
    "linux": {
        "total": "max by (instance) (node_memory_MemTotal_bytes{S})",
        "free": "max by (instance) (node_memory_MemAvailable_bytes{S})",
        "cpu": '100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{S,mode="idle"}[W])))',
        "net_in": "sum by (instance) (rate(node_network_receive_bytes_total{S," + LNX_NIC + "}[W]))",
        "net_out": "sum by (instance) (rate(node_network_transmit_bytes_total{S," + LNX_NIC + "}[W]))",
        "disk_read": "sum by (instance) (rate(node_disk_read_bytes_total{S}[W]))",
        "disk_write": "sum by (instance) (rate(node_disk_written_bytes_total{S}[W]))",
        "boot": "max by (instance) (node_boot_time_seconds{S})",
        "cores": 'count by (instance) (node_cpu_seconds_total{S,mode="idle"})',
        "procs": "max by (instance) (node_procs_running{S})",
        "vol_size": "max by (instance, mountpoint) (node_filesystem_size_bytes{S," + LNX_FS + "})",
        "vol_free": "max by (instance, mountpoint) (node_filesystem_avail_bytes{S," + LNX_FS + "})",
        "cpu_user": '100 * avg by (instance) (rate(node_cpu_seconds_total{S,mode="user"}[W]))',
        "cpu_system": '100 * avg by (instance) (rate(node_cpu_seconds_total{S,mode="system"}[W]))',
        "cached": "max by (instance) (node_memory_Cached_bytes{S} + node_memory_Buffers_bytes{S})",
        "swap_total": "max by (instance) (node_memory_SwapTotal_bytes{S})",
        "swap_free": "max by (instance) (node_memory_SwapFree_bytes{S})",
        "threads": "max by (instance) (node_processes_threads{S})",
        "queue": "max by (instance) (node_load1{S})",
        "tcp": "max by (instance) (node_netstat_Tcp_CurrEstab{S})",
        "iops_read": "sum by (instance) (rate(node_disk_reads_completed_total{S}[W]))",
        "iops_write": "sum by (instance) (rate(node_disk_writes_completed_total{S}[W]))",
        "vol_busy": "100 * max by (instance, device) (rate(node_disk_io_time_seconds_total{S}[W]))",
        "net_errors": _both("node_network_receive_errs_total", "node_network_transmit_errs_total", LNX_NIC),
        "link_speed": "max by (instance) (node_network_speed_bytes{S," + LNX_NIC + "})",
        "name": "node_uname_info{S}", "name_label": "nodename",
        "os": "node_os_info{S}", "os_label": "pretty_name",
        "find": "max by (instance, job) (last_over_time(node_memory_MemTotal_bytes[" + DISCOVERY_WINDOW + "]))",
    },
}

_cache: dict[tuple, tuple[float, object]] = {}
_lock = threading.Lock()


def server_id(job: str, instance: str) -> str:
    return hashlib.sha256(f"{job}|{instance}".encode()).hexdigest()[:12]


def _cached(key: tuple, fn):
    with _lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
    val = fn()
    with _lock:
        if len(_cache) > 200:
            _cache.clear()
        _cache[key] = (time.monotonic(), val)
    return val


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _q(kind: str, key: str, instances: list[str], window: str = "2m") -> str:
    sel = 'instance=~"' + "|".join(re.escape(i).replace("\\", "\\\\") for i in instances) + '"'
    return Q[kind][key].replace("{S,", "{" + sel + ",").replace("{S}", "{" + sel + "}").replace("[W]", f"[{window}]")


def _num(v) -> float | None:
    try:
        f = float(v)
        return None if f != f or f in (float("inf"), float("-inf")) else f
    except (TypeError, ValueError):
        return None


def _by_instance(rows: list[dict]) -> dict[str, float | None]:
    return {r["metric"].get("instance", ""): _num(r.get("value", [0, None])[1]) for r in rows}


def discover(prom: PromGateway) -> list[dict]:
    """Every server Prometheus scrapes with windows_exporter or node_exporter (internal: includes instance)."""
    def run():
        up = {(r["metric"].get("job", ""), r["metric"].get("instance", "")): _num(r["value"][1])
              for r in prom.query("up")}
        out = []
        for kind in ("windows", "linux"):
            for r in prom.query(Q[kind]["find"]):
                job, inst = r["metric"].get("job", ""), r["metric"].get("instance", "")
                out.append({"id": server_id(job, inst), "kind": kind, "job": job, "instance": inst,
                            "up": up.get((job, inst)) == 1.0})
        return out
    return _cached(("discover",), run)  # type: ignore[return-value]


def _labels(prom: PromGateway, kind: str, instances: list[str], key: str) -> dict[str, str]:
    lab = Q[kind][key + "_label"]
    q = _q(kind, key, instances)
    if key == "name":            # last known name, so a server that stops reporting keeps its name
        q = f"last_over_time({q}[1d])"
    return {r["metric"].get("instance", ""): r["metric"].get(lab, "") for r in prom.query(q)}


def list_servers(db: Session, prom: PromGateway) -> list[dict]:
    """For Settings: all servers with display name and the broker linked to each (no addresses)."""
    servers = discover(prom)
    names = dict(get_setting(db, "metrics.server_names") or {})
    links = dict(get_setting(db, "metrics.server_brokers") or {})
    host = {}
    for kind in ("windows", "linux"):
        inst = [s["instance"] for s in servers if s["kind"] == kind]
        if inst:
            host.update(_labels(prom, kind, inst, "name"))
    out = [{"id": s["id"], "name": names.get(s["id"]) or host.get(s["instance"]) or f"{s['job']} server",
            "host_name": host.get(s["instance"]) or None, "custom_name": names.get(s["id"]),
            "kind": s["kind"], "up": s["up"], "broker_code": links.get(s["id"])} for s in servers]
    return sorted(out, key=lambda x: x["name"].lower())


def broker_server_ids(db: Session, broker_code: str) -> list[str]:
    links = dict(get_setting(db, "metrics.server_brokers") or {})
    return sorted(i for i, c in links.items() if c.lower() == broker_code.lower())


def broker_health(db: Session, prom: PromGateway, broker_code: str, rng: str = "1h") -> dict:
    if rng not in RANGES:
        raise ValueError("range must be one of " + ", ".join(RANGES))
    ids = set(broker_server_ids(db, broker_code))
    if not ids:
        return {"range": rng, "servers": []}
    names = dict(get_setting(db, "metrics.server_names") or {})
    servers = [s for s in discover(prom) if s["id"] in ids][:20]
    key = ("health", tuple(sorted(s["id"] for s in servers)), rng)
    return _cached(key, lambda: _health(prom, servers, names, rng))  # type: ignore[return-value]


def _health(prom: PromGateway, servers: list[dict], names: dict, rng: str) -> dict:
    span, step = RANGES[rng]
    end = time.time()
    start = end - span
    window = f"{max(120, int(step * 4))}s"
    result = []
    for kind in ("windows", "linux"):
        group = [s for s in servers if s["kind"] == kind]
        if not group:
            continue
        inst = [s["instance"] for s in group]
        now = {k: _by_instance(prom.query(_q(kind, k, inst))) for k in
               ("total", "free", "cpu", "net_in", "net_out", "disk_read", "disk_write", "boot", "cores", "procs",
                "cpu_user", "cpu_system", "cached", "swap_total", "swap_free", "threads", "queue", "tcp",
                "iops_read", "iops_write", "net_errors", "link_speed")}
        busy: dict[str, dict[str, float | None]] = {}
        for r in prom.query(_q(kind, "vol_busy", inst)):
            m = r["metric"]
            busy.setdefault(m.get("instance", ""), {})[m.get("volume") or m.get("device") or "?"] = _num(r["value"][1])
        host = _labels(prom, kind, inst, "name")
        osn = _labels(prom, kind, inst, "os")
        vols: dict[str, dict[str, dict]] = {}
        vl = "volume" if kind == "windows" else "mountpoint"
        for k in ("vol_size", "vol_free"):
            for r in prom.query(_q(kind, k, inst)):
                v = vols.setdefault(r["metric"].get("instance", ""), {}).setdefault(r["metric"].get(vl, "?"), {})
                v[k] = _num(r["value"][1])
        series: dict[str, dict[str, list]] = {}
        mem_q = f"100 * (1 - {_q(kind, 'free', inst)} / {_q(kind, 'total', inst)})"
        for name, q in (("cpu", _q(kind, "cpu", inst, window)), ("memory", mem_q),
                        ("net_in", _q(kind, "net_in", inst, window)), ("net_out", _q(kind, "net_out", inst, window)),
                        ("disk_read", _q(kind, "disk_read", inst, window)),
                        ("disk_write", _q(kind, "disk_write", inst, window))):
            for r in prom.query_range(q, start, end, step):
                series.setdefault(r["metric"].get("instance", ""), {})[name] = [
                    [float(t), _num(v)] for t, v in r.get("values", [])]
        for s in group:
            i = s["instance"]
            total, free = now["total"].get(i), now["free"].get(i)
            disks = []
            for vol, d in sorted(vols.get(i, {}).items()):
                size, fr = d.get("vol_size"), d.get("vol_free")
                if not size:
                    continue
                disks.append({"name": vol, "size_bytes": size, "free_bytes": fr,
                              "used_bytes": None if fr is None else size - fr,
                              "used_pct": None if fr is None else round(100 * (1 - fr / size), 1),
                              "busy_pct": busy.get(i, {}).get(vol)})
            boot = now["boot"].get(i)
            ser = series.get(i, {})
            result.append({
                "id": s["id"], "kind": kind,
                "name": names.get(s["id"]) or host.get(i) or f"{s['job']} server",
                "host_name": host.get(i) or None, "os": osn.get(i) or None,
                "up": s["up"],
                "cpu_pct": now["cpu"].get(i), "cores": now["cores"].get(i),
                "cpu_user_pct": now["cpu_user"].get(i), "cpu_system_pct": now["cpu_system"].get(i),
                "queue": now["queue"].get(i), "queue_label": "Processor queue" if kind == "windows" else "Load (1 min)",
                "memory": {"total_bytes": total, "used_bytes": None if total is None or free is None else total - free,
                           "available_bytes": free, "cached_bytes": now["cached"].get(i),
                           "used_pct": None if not total or free is None else round(100 * (1 - free / total), 1)},
                "swap": _swap(now["swap_total"].get(i), now["swap_free"].get(i), kind),
                "storage": _storage(disks),
                "disk_busy_pct": max((v for v in busy.get(i, {}).values() if v is not None), default=None),
                "iops": {"read": now["iops_read"].get(i), "write": now["iops_write"].get(i)},
                "tcp_connections": now["tcp"].get(i), "threads": now["threads"].get(i),
                "network_errors_1h": now["net_errors"].get(i),
                "link_speed_bytes": (now["link_speed"].get(i) or 0) > 0 and now["link_speed"].get(i) or None,
                "disks": disks,
                "network": {"in_bytes_per_s": now["net_in"].get(i), "out_bytes_per_s": now["net_out"].get(i)},
                "disk_io": {"read_bytes_per_s": now["disk_read"].get(i), "write_bytes_per_s": now["disk_write"].get(i)},
                "uptime_seconds": None if boot is None else max(0.0, end - boot),
                "processes": now["procs"].get(i),
                "series": {k: ser.get(k, []) for k in ("cpu", "memory", "net_in", "net_out", "disk_read", "disk_write")},
            })
    result.sort(key=lambda x: x["name"].lower())
    return {"range": rng, "step_seconds": step, "from": start, "to": end, "servers": result}


def _swap(total, free, kind) -> dict:
    label = "Page file" if kind == "windows" else "Swap"
    if not total:
        return {"label": label, "total_bytes": total, "used_bytes": None, "used_pct": None}
    used = None if free is None else total - free
    return {"label": label, "total_bytes": total, "used_bytes": used,
            "used_pct": None if used is None else round(100 * used / total, 1)}


def _storage(disks: list[dict]) -> dict:
    size = sum(d["size_bytes"] or 0 for d in disks)
    free = sum(d["free_bytes"] or 0 for d in disks if d["free_bytes"] is not None)
    return {"total_bytes": size or None, "free_bytes": free if size else None,
            "used_bytes": size - free if size else None,
            "used_pct": round(100 * (1 - free / size), 1) if size else None}


def overview_health(db: Session, prom: PromGateway, broker_codes: set[str] | None, rng: str = "1h") -> dict:
    """Every server the user may see, each with the broker it is linked to.

    broker_codes=None (administrators): all servers, including ones not linked to a broker yet.
    Otherwise only servers linked to one of the given brokers.
    """
    if rng not in RANGES:
        raise ValueError("range must be one of " + ", ".join(RANGES))
    links = {k: v.upper() for k, v in dict(get_setting(db, "metrics.server_brokers") or {}).items()}
    names = dict(get_setting(db, "metrics.server_names") or {})
    allowed = None if broker_codes is None else {c.upper() for c in broker_codes}
    servers = [s for s in discover(prom) if allowed is None or links.get(s["id"]) in allowed][:40]
    out: dict = {"range": rng, "servers": []}
    if servers:
        key = ("health", tuple(sorted(s["id"] for s in servers)), rng)
        out = dict(_cached(key, lambda: _health(prom, servers, names, rng)))  # type: ignore[arg-type]
        out["servers"] = [{**s, "broker_code": links.get(s["id"])} for s in out["servers"]]
    out["unlinked"] = sum(1 for s in out["servers"] if not s["broker_code"])
    return out


def other_targets(prom: PromGateway) -> list[dict]:
    """Prometheus targets that are not servers with a Windows/Linux exporter (job name and state only)."""
    known = {(s["job"], s["instance"]) for s in discover(prom)}
    out: dict[str, dict] = {}
    for r in prom.query("up"):
        job, inst = r["metric"].get("job", ""), r["metric"].get("instance", "")
        if (job, inst) in known:
            continue
        o = out.setdefault(job, {"job": job, "targets": 0, "up": 0})
        o["targets"] += 1
        o["up"] += 1 if _num(r["value"][1]) == 1.0 else 0
    return sorted(out.values(), key=lambda x: x["job"])


# ------------------------------------------------------------- patterns (2.9.0)
PATTERN_DAYS = (1, 7, 14)


def _pattern(points: list[tuple[float, float]], tz: str, step: float) -> dict:
    """Busiest hours of the day and unusual spikes in one series of percentages."""
    from statistics import mean, pstdev
    from zoneinfo import ZoneInfo

    vals = [v for _, v in points]
    if not vals:
        return {"avg": None, "peak": None, "hours": [None] * 24, "busiest": [], "quietest": None, "spikes": []}
    z = ZoneInfo(tz)
    by_hour: dict[int, list[float]] = {}
    for t, val in points:
        by_hour.setdefault(datetime.fromtimestamp(t, z).hour, []).append(val)
    hours = [round(mean(by_hour[h]), 1) if h in by_hour else None for h in range(24)]
    ranked = sorted((h for h in range(24) if hours[h] is not None), key=lambda h: -hours[h])
    avg = mean(vals)
    # a spike is a reading far above what this server normally shows at that hour of the day,
    # so a busy hour that comes back every day is a "busiest hour", not a spike
    from statistics import median
    base = {h: median(v) for h, v in by_hour.items()}
    resid = [val - base[datetime.fromtimestamp(t, z).hour] for t, val in points]
    rise = max(20.0, 3 * pstdev(resid))
    line = round(avg + rise, 1)
    spikes, cur = [], None
    for (t, val), r in zip(points, resid):
        if r >= rise and val >= 40:
            if cur and t - cur["end"] <= step * 1.5:
                cur["end"] = t
                if val > cur["peak"]:
                    cur["peak"], cur["at"] = val, t
            else:
                cur = {"start": t, "end": t, "peak": val, "at": t}
                spikes.append(cur)
        elif cur and t - cur["end"] > step * 1.5:
            cur = None
    pk_t, pk_v = max(points, key=lambda p: p[1])
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()  # noqa: E731
    return {"avg": round(avg, 1), "peak": {"value": round(pk_v, 1), "at": iso(pk_t)}, "hours": hours,
            "busiest": ranked[:3], "quietest": ranked[-1] if ranked else None, "spike_line": round(line, 1),
            "spikes": [{"start": iso(s["start"]), "end": iso(s["end"] + step), "peak": round(s["peak"], 1), "at": iso(s["at"])}
                       for s in spikes][-10:][::-1]}


def patterns(db: Session, prom: PromGateway, server_id: str, days: int, tz: str) -> dict | None:
    """CPU and memory over the last days: average per hour of day (busiest hours) and spikes."""
    srv = next((s for s in discover(prom) if s["id"] == server_id), None)
    if srv is None:
        return None
    end = time.time()
    span = days * 86400
    step = max(60.0, round(span / 1000 / 60) * 60)            # about 1000 points
    window = f"{int(max(120, step * 2))}s"
    kind, inst = srv["kind"], [srv["instance"]]
    mem_q = f"100 * (1 - {_q(kind, 'free', inst)} / {_q(kind, 'total', inst)})"

    def series(q: str) -> list[tuple[float, float]]:
        rows = prom.query_range(q, end - span, end, step)
        return [(float(t), float(v)) for t, v in (rows[0].get("values", []) if rows else []) if _num(v) is not None]

    def run():
        return {"server_id": server_id, "days": days, "step_seconds": step, "timezone": tz,
                "cpu": _pattern(series(_q(kind, "cpu", inst, window)), tz, step),
                "memory": _pattern(series(mem_q), tz, step)}
    return _cached(("patterns", server_id, days), run)  # type: ignore[return-value]
