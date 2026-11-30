"""FastAPI application (API process). Background workers run in a separate process.

Standalone mode: when FRONTEND_DIST points at the built UI, this one process serves the
UI and the API on API_PORT (8090 by default), so no nginx change is needed.
"""
from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.v1 import (
    alerts,
    applications,
    auth,
    brokers,
    discovery,
    health,
    hosts,
    monitoring,
    settings,
    sources,
    stream,
    clients,
    notifications,
    server_health,
    requests,
    versions,
    users,
)
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging

logger = logging.getLogger("api")

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


class SecurityHeaders:
    """Pure ASGI middleware (does not buffer streamed responses such as SSE)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        is_api = scope.get("path", "").startswith("/api/")
        is_asset = scope.get("path", "").startswith("/assets/")

        async def _send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                names = {k.lower() for k, _ in headers}

                def add(k: str, v: str):
                    if k.encode() not in names:
                        headers.append((k.encode(), v.encode()))

                add("x-content-type-options", "nosniff")
                add("x-frame-options", "DENY")
                add("referrer-policy", "no-referrer")
                add("content-security-policy", CSP)
                if is_asset:
                    add("cache-control", "public, max-age=31536000, immutable")
                else:
                    add("cache-control", "no-store" if is_api else "no-cache")
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, _send)


def _watchdog(stop: threading.Event) -> None:
    """If the worker process stops heart-beating, record a platform incident (shown in the UI)."""
    from app.database.session import get_session_factory
    from app.models import WorkerStatus
    from app.models.enums import AlertSeverity, AlertType
    from app.services import alerts as alert_svc

    s = get_settings()
    while not stop.wait(30):
        try:
            with get_session_factory()() as db:
                row = db.get(WorkerStatus, "heartbeat")
                now = datetime.now(timezone.utc)
                stale = row is not None and row.last_heartbeat_at is not None and (
                    now - row.last_heartbeat_at).total_seconds() > s.worker_stale_after_seconds
                key = "system:worker:process"
                if stale:
                    alert_svc.open_alert(
                        db, dedup_key=key, alert_type=AlertType.MONITORING_WORKER_FAILURE,
                        severity=AlertSeverity.CRITICAL, title="Monitoring worker process not running",
                        description=f"No worker heartbeat since {alert_svc.fmt_local(row.last_heartbeat_at)}; "
                                    "heartbeat monitoring is paused. Check `systemctl status ma-heartbeat-worker`.",
                        now=now,
                    )
                    db.commit()
                elif alert_svc.resolve_by_key(db, key, now, note="Worker heart-beating again"):
                    db.commit()
        except Exception:  # noqa: BLE001
            logger.debug("watchdog iteration failed", exc_info=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    configure_logging(s.log_level, s.log_format)
    for problem in s.validate_for_runtime():
        logger.error("Configuration error: %s", problem)
    stop = threading.Event()
    if s.environment != "test":
        threading.Thread(target=_watchdog, args=(stop,), name="watchdog", daemon=True).start()
    logger.info("API %s started", __version__)
    yield
    stop.set()
    logger.info("API stopping")


def _mount_frontend(app: FastAPI, dist: str) -> None:
    index = os.path.join(dist, "index.html")
    if not os.path.isfile(index):
        logger.error("FRONTEND_DIST=%s has no index.html; UI not served", dist)
        return
    if os.path.isdir(os.path.join(dist, "assets")):
        app.mount("/assets", StaticFiles(directory=os.path.join(dist, "assets")), name="assets")
    if os.path.isdir(os.path.join(dist, "brand")):
        app.mount("/brand", StaticFiles(directory=os.path.join(dist, "brand")), name="brand")
    root_files = {f for f in os.listdir(dist) if os.path.isfile(os.path.join(dist, f)) and f != "index.html"}

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/") or path == "api":
            return JSONResponse({"error": {"code": "not_found", "message": "Not found", "details": None}}, 404)
        if path in root_files:
            return FileResponse(os.path.join(dist, path))
        return FileResponse(index, media_type="text/html")


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="Modern Algos Multi-Broker Heartbeat Monitoring Platform",
        version=__version__,
        description="Elasticsearch log-source discovery and heartbeat monitoring.",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    install_error_handlers(app)
    if s.cors_origin_list:
        app.add_middleware(CORSMiddleware, allow_origins=s.cors_origin_list, allow_credentials=False,
                           allow_methods=["*"], allow_headers=["Authorization", "Content-Type"])
    app.add_middleware(SecurityHeaders)
    v1 = APIRouter(prefix="/api/v1")
    for module in (auth, health, sources, brokers, hosts, applications, discovery, monitoring, alerts, users,
                   settings, stream, server_health, notifications, clients, versions, requests):
        v1.include_router(module.router)
    app.include_router(v1)
    if s.frontend_dist:
        _mount_frontend(app, s.frontend_dist)
    return app


app = create_app()
