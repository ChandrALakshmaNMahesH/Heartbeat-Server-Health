"""Minimal read-only client for the Prometheus HTTP API (instant and range queries only).

Uses the standard library, so nothing new is installed. Only GET requests to
/api/v1/query and /api/v1/query_range are made; Prometheus is never configured or changed.
"""
from __future__ import annotations

import base64
import json
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Protocol

from app.core.config import Settings, get_settings
from app.integrations.elasticsearch.client import scrub


class PrometheusUnavailable(Exception):
    pass


class PrometheusQueryError(Exception):
    pass


class PromGateway(Protocol):
    def query(self, promql: str) -> list[dict]: ...
    def query_range(self, promql: str, start: float, end: float, step: float) -> list[dict]: ...


class PrometheusClient:
    def __init__(self, settings: Settings | None = None):
        s = settings or get_settings()
        self.base = s.prometheus_url.rstrip("/")
        self.timeout = s.prometheus_timeout_seconds
        self.headers = {"Accept": "application/json"}
        if s.prometheus_username:
            tok = base64.b64encode(f"{s.prometheus_username}:{s.prometheus_password}".encode()).decode()
            self.headers["Authorization"] = f"Basic {tok}"
        self.ctx = None
        if self.base.startswith("https") and not s.prometheus_verify_certs:
            self.ctx = ssl._create_unverified_context()  # noqa: S323 - opt-in, internal endpoint

    def _get(self, path: str, params: dict) -> list[dict]:
        url = f"{self.base}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers=self.headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx) as r:  # noqa: S310
                body = json.loads(r.read().decode())
        except urllib.error.HTTPError as exc:
            try:
                err = json.loads(exc.read().decode()).get("error", "")
            except Exception:  # noqa: BLE001
                err = ""
            if exc.code in (400, 422):
                raise PrometheusQueryError(scrub(err or f"HTTP {exc.code}")[:300]) from exc
            raise PrometheusUnavailable(f"Prometheus answered HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise PrometheusUnavailable("Prometheus is not reachable") from exc
        if body.get("status") != "success":
            raise PrometheusQueryError(scrub(str(body.get("error", "query failed")))[:300])
        return body.get("data", {}).get("result", [])

    def query(self, promql: str) -> list[dict]:
        return self._get("/api/v1/query", {"query": promql})

    def query_range(self, promql: str, start: float, end: float, step: float) -> list[dict]:
        return self._get("/api/v1/query_range", {"query": promql, "start": f"{start:.3f}", "end": f"{end:.3f}",
                                                 "step": f"{step:g}"})


_gw: PromGateway | None = None
_lock = threading.Lock()


def get_prom_gateway() -> PromGateway:
    global _gw
    with _lock:
        if _gw is None:
            _gw = PrometheusClient()
        return _gw


def set_prom_gateway(gw: PromGateway | None) -> None:
    global _gw
    with _lock:
        _gw = gw
