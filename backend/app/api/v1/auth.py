from __future__ import annotations

import threading
import time
from collections import deque
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, get_db, get_scope, AccessScope
from app.core.config import get_settings
from app.core.errors import AppError, BadRequest
from app.core.permissions import ROLE_PERMISSIONS, effective_permissions
from app.core.security import create_access_token, hash_password, password_problems, verify_password
from app.database.base import utcnow
from app.models import User
from app.schemas import serializers as ser
from app.schemas.common import ChangePasswordRequest, LoginRequest
from app.services.audit import audit

router = APIRouter(prefix="/auth", tags=["Authentication"])

# Constant-time-ish dummy hash so unknown usernames take as long as wrong passwords.
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password-1")


_attempts: dict[str, deque] = {}
_attempts_lock = threading.Lock()
LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_PER_IP = 30


def _rate_limited(ip: str | None) -> bool:
    """Per-address login throttle (in addition to per-account lockout); replaces the nginx
    limit used in earlier versions, since the platform now runs standalone."""
    now = time.monotonic()
    key = ip or "?"
    with _attempts_lock:
        q = _attempts.setdefault(key, deque())
        while q and now - q[0] > LOGIN_WINDOW_SECONDS:
            q.popleft()
        if len(q) >= LOGIN_MAX_PER_IP:
            return True
        q.append(now)
        if len(_attempts) > 10000:
            _attempts.clear()
        return False


@router.post("/login")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    ip = client_ip(request)
    if _rate_limited(ip):
        raise AppError(429, "too_many_attempts", "Too many sign-in attempts from this address; wait a few minutes")
    user = db.query(User).filter(User.username == body.username.strip()).one_or_none()
    invalid = AppError(401, "invalid_credentials", "Invalid username or password")
    if user is None:
        verify_password(body.password, _DUMMY_HASH)
        audit(db, None, "auth.login_failed", "user", None, {"username": body.username[:64]}, ip)
        db.commit()
        raise invalid
    now = utcnow()
    if user.locked_until and user.locked_until > now:
        audit(db, user, "auth.login_locked", "user", user.id, {}, ip)
        db.commit()
        raise AppError(423, "account_locked", "Account temporarily locked after repeated failed sign-ins")
    if not verify_password(body.password, user.password_hash) or not user.is_active:
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= s.login_max_failures:
            user.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
            user.failed_login_attempts = 0
        audit(db, user, "auth.login_failed", "user", user.id, {"inactive": not user.is_active}, ip)
        db.commit()
        raise invalid
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    token, exp = create_access_token(user.id, user.token_version)
    audit(db, user, "auth.login", "user", user.id, {}, ip)
    return {"access_token": token, "token_type": "bearer", "expires_at": exp.isoformat(), "user": _me(user)}


@router.post("/logout")
def logout(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Invalidate all tokens for this user (stateless JWT + token_version).
    user.token_version += 1
    audit(db, user, "auth.logout", "user", user.id, {}, client_ip(request))
    return {"message": "Signed out"}


def _me(user: User) -> dict:
    d = ser.user(user)
    d["permissions"] = sorted(effective_permissions(user.role.name, user.grants or []))
    return d


@router.get("/me")
def me(scope: AccessScope = Depends(get_scope), db: Session = Depends(get_db)):
    from app.models import Broker

    d = _me(scope.user)
    q = db.query(Broker).order_by(Broker.name)
    q = scope.filter_brokers(q, Broker.id)
    d["brokers"] = [ser.broker_ref(b) for b in q.all()]
    return d


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise BadRequest("Current password is incorrect")
    problems = password_problems(body.new_password)
    if problems:
        raise BadRequest("Password " + "; ".join(problems))
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.token_version += 1
    audit(db, user, "auth.change_password", "user", user.id, {}, client_ip(request))
    return {"message": "Password changed; please sign in again"}
