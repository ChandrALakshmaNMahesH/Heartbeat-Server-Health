"""Server-Sent Events: GET /api/v1/stream

The browser opens one long-lived request (fetch with the Authorization header, so the
token never appears in a URL or log). The server checks the database every
``SSE_CHECK_SECONDS`` and sends a ``snapshot`` event only when something the dashboard
shows has changed; otherwise it sends a comment line every ``SSE_KEEPALIVE_SECONDS`` so
proxies keep the connection open. The user's account is re-checked periodically, so
deactivating a user or signing them out ends their stream within ``REVALIDATE_SECONDS``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
from datetime import datetime, timezone

import jwt
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from fastapi.security.utils import get_authorization_scheme_param
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.permissions import P_READ, SUPER_ADMIN, has_permission
from app.core.security import decode_access_token
from app.database.session import get_session_factory
from app.models import User
from app.services.live import SnapshotCache

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Live updates"])

REVALIDATE_SECONDS = 30
_cache: SnapshotCache | None = None
_active = 0
_active_lock = threading.Lock()


def _snapshot_cache() -> SnapshotCache:
    global _cache
    if _cache is None:
        _cache = SnapshotCache(ttl=max(0.5, get_settings().sse_check_seconds * 0.9))
    return _cache


def _authenticate(token: str) -> tuple[int, int, set[int] | None]:
    """Returns (user_id, token_version, broker_ids or None for all). Raises AppError."""
    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "token_expired", "Session expired; please sign in again") from exc
    except jwt.PyJWTError as exc:
        raise AppError(401, "unauthorized", "Authentication required") from exc
    with get_session_factory()() as db:
        user = db.get(User, int(payload["sub"]))
        if user is None or not user.is_active or user.token_version != payload.get("tv"):
            raise AppError(401, "unauthorized", "Authentication required")
        if not has_permission(user.role.name, P_READ):
            raise AppError(403, "forbidden", "You do not have permission to perform this action")
        scope = None if user.role.name == SUPER_ADMIN else {a.broker_id for a in user.broker_access}
        return user.id, user.token_version, scope


def _sse(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


def _fingerprint(snap: dict) -> str:
    stable = {k: v for k, v in snap.items() if k != "last_cycle_at"}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, default=str).encode()).hexdigest()


@router.get("/stream", summary="Live dashboard updates (text/event-stream)")
async def stream(request: Request):
    scheme, token = get_authorization_scheme_param(request.headers.get("authorization"))
    if scheme.lower() != "bearer" or not token:
        raise AppError(401, "unauthorized", "Authentication required")
    user_id, tv, broker_ids = await run_in_threadpool(_authenticate, token)
    s = get_settings()
    global _active
    with _active_lock:
        if _active >= s.sse_max_connections:
            raise AppError(503, "too_many_streams", "Too many live connections; try again shortly")
        _active += 1
    sf = get_session_factory()
    cache = _snapshot_cache()

    async def gen():
        global _active
        nonlocal broker_ids
        last_fp = None
        loop = asyncio.get_running_loop()
        last_sent = loop.time()
        last_auth = loop.time()
        try:
            yield b"retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                now = loop.time()
                if now - last_auth >= REVALIDATE_SECONDS:
                    try:
                        uid, tv2, ids = await run_in_threadpool(_authenticate, token)
                    except AppError as exc:
                        yield _sse("auth", {"code": exc.code, "message": exc.message})
                        break
                    if uid != user_id or tv2 != tv:
                        yield _sse("auth", {"code": "unauthorized", "message": "Authentication required"})
                        break
                    broker_ids = ids
                    last_auth = now
                try:
                    snap = await run_in_threadpool(cache.get, sf, broker_ids)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Live snapshot failed: %s", str(exc).splitlines()[0][:200])
                    yield _sse("error", {"message": "Live data temporarily unavailable"})
                    await asyncio.sleep(max(2.0, s.sse_check_seconds))
                    continue
                fp = _fingerprint(snap)
                if fp != last_fp:
                    payload = {**snap, "sent_at": datetime.now(timezone.utc).isoformat()}
                    yield _sse("snapshot", payload)
                    last_fp = fp
                    last_sent = loop.time()
                elif loop.time() - last_sent >= s.sse_keepalive_seconds:
                    yield _sse("ping", {"last_cycle_at": snap.get("last_cycle_at"),
                                        "sent_at": datetime.now(timezone.utc).isoformat()})
                    last_sent = loop.time()
                await asyncio.sleep(s.sse_check_seconds)
        except asyncio.CancelledError:
            pass
        finally:
            with _active_lock:
                _active -= 1

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
