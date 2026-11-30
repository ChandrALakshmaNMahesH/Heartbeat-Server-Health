"""Read-only Elasticsearch 7.x gateway.

The gateway deliberately exposes only read operations (info, cat indices, mappings,
search, msearch). There is no code path in this application that writes to
Elasticsearch. Additionally, deploy with an Elasticsearch user that only has
``read``, ``view_index_metadata`` and ``monitor`` privileges (see
docs/ELASTICSEARCH_INTEGRATION.md).
"""
from __future__ import annotations

import logging
import re
import threading
from typing import Any, Protocol

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class ElasticsearchUnavailable(Exception):
    """Connection-level failure: cluster unreachable, timeout, TLS/auth failure."""


class ElasticsearchQueryError(Exception):
    """The cluster answered but rejected the request (bad query, missing field, 4xx)."""


_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s'\")>]+", re.I)
_ADDR = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b|\b(?:host|hostname)='[^']*'|\bport=\d+")
_OBJ = re.compile(r"<[^<>]* object at 0x[0-9a-f]+>")


def scrub(message: str) -> str:
    """Remove addresses, URLs and credentials from an error message before it is stored
    or shown (error text reaches the UI; infrastructure details must not)."""
    s = get_settings()
    out = _OBJ.sub("<connection>", str(message))
    out = _URL.sub("[elasticsearch]", out)
    out = _ADDR.sub("[address]", out)
    for secret in (s.es_password, s.es_api_key, s.es_username):
        if secret and len(secret) >= 3:
            out = out.replace(secret, "***")
    return out[:500]


class ESGateway(Protocol):
    def info(self) -> dict: ...
    def cat_indices(self, pattern: str = "*") -> list[dict]: ...
    def get_mapping(self, index: str) -> dict: ...
    def search(self, index: str, body: dict, timeout_seconds: int | None = None) -> dict: ...
    def msearch(self, searches: list[tuple[str, dict]]) -> list[dict]: ...


class ElasticsearchGateway:
    def __init__(self, settings: Settings | None = None):
        from elasticsearch import Elasticsearch  # imported lazily so tests need not reach a cluster

        s = settings or get_settings()
        self._timeout = s.es_timeout_seconds
        kwargs: dict[str, Any] = {
            "hosts": [s.es_url],
            "timeout": s.es_timeout_seconds,
            "max_retries": 1,
            "retry_on_timeout": False,
        }
        if s.es_api_key:
            key = s.es_api_key
            kwargs["api_key"] = tuple(key.split(":", 1)) if ":" in key else key
        elif s.es_username:
            kwargs["http_auth"] = (s.es_username, s.es_password)
        if s.es_url.lower().startswith("https"):
            kwargs["verify_certs"] = s.es_verify_certs
            if s.es_ca_certs:
                kwargs["ca_certs"] = s.es_ca_certs
            if not s.es_verify_certs:
                kwargs["ssl_show_warn"] = False
        self._es = Elasticsearch(**kwargs)

    # -- error translation ------------------------------------------------
    @staticmethod
    def _translate(exc: Exception) -> Exception:
        from elasticsearch import exceptions as ex

        if isinstance(exc, (ex.ConnectionError, ex.ConnectionTimeout)):
            return ElasticsearchUnavailable(f"Elasticsearch unreachable: {type(exc).__name__}: {scrub(str(exc))}")
        if isinstance(exc, ex.AuthenticationException):
            return ElasticsearchUnavailable("Elasticsearch authentication failed (check ES_USERNAME/ES_PASSWORD)")
        if isinstance(exc, ex.AuthorizationException):
            return ElasticsearchQueryError(f"Elasticsearch authorization denied: {scrub(str(exc))}")
        if isinstance(exc, ex.TransportError):
            status = getattr(exc, "status_code", None)
            if isinstance(status, int) and status >= 500:
                return ElasticsearchUnavailable(f"Elasticsearch server error {status}: {scrub(str(exc.error))}")
            return ElasticsearchQueryError(f"Elasticsearch rejected request ({status}): {scrub(str(exc.error))}")
        return exc

    def _call(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            raise self._translate(exc) from exc

    # -- read operations --------------------------------------------------
    def info(self) -> dict:
        return self._call(self._es.info)

    def cat_indices(self, pattern: str = "*") -> list[dict]:
        return self._call(
            self._es.cat.indices,
            index=pattern,
            format="json",
            bytes="b",
            h="index,health,status,pri,rep,docs.count,store.size,creation.date",
            expand_wildcards="open",
        )

    def get_mapping(self, index: str) -> dict:
        return self._call(
            self._es.indices.get_mapping, index=index, ignore_unavailable=True, allow_no_indices=True
        )

    def search(self, index: str, body: dict, timeout_seconds: int | None = None) -> dict:
        return self._call(
            self._es.search,
            index=index,
            body=body,
            ignore_unavailable=True,
            allow_no_indices=True,
            request_timeout=timeout_seconds or self._timeout,
        )

    def msearch(self, searches: list[tuple[str, dict]]) -> list[dict]:
        lines: list[dict] = []
        for index, body in searches:
            lines.append({"index": index, "ignore_unavailable": True, "allow_no_indices": True})
            lines.append(body)
        resp = self._call(self._es.msearch, body=lines, request_timeout=self._timeout)
        return resp.get("responses", [])


_gateway: ESGateway | None = None
_lock = threading.Lock()


def get_es_gateway() -> ESGateway:
    global _gateway
    with _lock:
        if _gateway is None:
            _gateway = ElasticsearchGateway()
        return _gateway


def set_es_gateway(gw: ESGateway | None) -> None:
    """Test hook / runtime override."""
    global _gateway
    with _lock:
        _gateway = gw
