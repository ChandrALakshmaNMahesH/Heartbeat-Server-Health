"""Tiny stand-in for the Prometheus HTTP API used by unit tests.

It does not evaluate PromQL; it recognises which metric a query asks for and returns canned
per-instance values. The PromQL itself was checked against a real Prometheus 2.53 scraping
windows_exporter-shaped and node_exporter targets (see docs/TEST_REPORT.md)."""
import re
import time

WIN = {"10.200.1.25:9182": ("EC2AMAZ-J5H47MT", 4, 16), "10.200.1.22:9182": ("EC2AMAZ-KTOPNTV", 8, 32)}


class FakePrometheus:
    def __init__(self):
        self.down = False
        self.calls: list[str] = []
        self.up = {i: 1 for i in WIN}
        self.free_frac = 0.25           # memory: 75 % used by default

    def _vec(self, q, fn, label=None):
        insts = re.findall(r'instance=~"([^"]+)"', q)
        allowed = set(insts[0].replace("\\\\.", ".").replace("\\.", ".").split("|")) if insts else set(WIN)
        out = []
        for inst, (host, cores, ram) in WIN.items():
            if inst not in allowed:
                continue
            v = fn(inst, host, cores, ram)
            if v is None:
                continue
            m = {"instance": inst, "job": "windows", **(label(inst, host) if label else {})}
            out.append({"metric": m, "value": [time.time(), str(v)]})
        return out

    def query(self, q):
        from app.integrations.prometheus.client import PrometheusUnavailable
        self.calls.append(q)
        if self.down:
            raise PrometheusUnavailable("Prometheus is not reachable")
        if q == "up":
            return [{"metric": {"instance": i, "job": "windows"}, "value": [0, str(v)]} for i, v in self.up.items()]
        if "node_" in q and "windows_" not in q:
            return []
        if "last_over_time(windows_cs_physical_memory_bytes" in q:
            return self._vec(q, lambda i, h, c, r: r * 2**30)
        if "windows_cs_hostname" in q:
            rows = self._vec(q, lambda *a: 1, lambda i, h: {"hostname": h})
            if "last_over_time" not in q:                 # like Prometheus: no current sample from a server that is down
                rows = [r for r in rows if self.up.get(r["metric"].get("instance")) == 1]
            return rows
        if q.startswith("windows_os_info"):
            return self._vec(q, lambda *a: 1, lambda i, h: {"product": "Microsoft Windows Server 2019 Datacenter"})
        if "logical_disk_size_bytes" in q:
            return [x for v in ("C:", "D:") for x in self._vec(q, lambda *a: 100 * 2**30, lambda i, h, v=v: {"volume": v})]
        if "logical_disk_free_bytes" in q:
            return [x for v, f in (("C:", 40), ("D:", 8)) for x in self._vec(q, lambda *a, f=f: f * 2**30, lambda i, h, v=v: {"volume": v})]
        if "idle_seconds_total" in q:
            return [x for v in ("C:", "D:") for x in self._vec(q, lambda *a: 12.5, lambda i, h, v=v: {"volume": v})]
        table = [("logical_processors", lambda i, h, c, r: c),
                 ("paging_limit", lambda *a: 8 * 2**30), ("paging_free", lambda *a: 6 * 2**30), ("free_bytes", lambda i, h, c, r: r * 2**30 * self.free_frac), ("physical_memory_bytes", lambda i, h, c, r: r * 2**30),
                 ('mode="user"', lambda *a: 20.0), ('mode="privileged"', lambda *a: 5.0), ('mode="idle"', lambda *a: 25.0),
                 ("system_up_time", lambda *a: time.time() - 86400),
                 ("os_processes", lambda *a: 150), ("bytes_received", lambda *a: 1e6), ("bytes_sent", lambda *a: 2e5),
                 ("disk_read_bytes", lambda *a: 3e6), ("disk_write_bytes", lambda *a: 1e6), ("reads_total", lambda *a: 40),
                 ("writes_total", lambda *a: 90), ("system_threads", lambda *a: 2000), ("queue_length", lambda *a: 1),
                 ("tcp_connections", lambda *a: 120), ("errors_total", lambda *a: 0), ("current_bandwidth", lambda *a: 1.25e9)]
        for key, fn in table:
            if key in q:
                return self._vec(q, fn)
        return []

    def query_range(self, q, start, end, step):
        vec = self.query(q) if "100 * (1 - (" not in q else self._vec(q, lambda *a: 75.0)
        n = int((end - start) // step) + 1
        return [{"metric": r["metric"], "values": [[start + k * step, r["value"][1]] for k in range(n)]} for r in vec]
