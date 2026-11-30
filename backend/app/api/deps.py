"""Request dependencies: DB session, authentication, permissions, broker scoping.

Broker isolation is enforced here, server-side: every list/read/write endpoint that
touches broker-owned data filters by ``AccessScope.broker_ids`` or calls
``scope.require_broker(...)``.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import jwt
from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import false
from sqlalchemy.orm import Session

from app.core.errors import AppError, Forbidden, NotFound
from app.core.permissions import SUPER_ADMIN, has_permission
from app.core.security import decode_access_token
from app.database.session import get_session_factory
from app.integrations.elasticsearch.client import ESGateway, get_es_gateway
from app.models import User

bearer = HTTPBearer(auto_error=False)


def get_db() -> Iterator[Session]:
    db = get_session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_es() -> ESGateway:
    return get_es_gateway()


def client_ip(request: Request) -> str | None:
    """Peer address. X-Forwarded-For is NOT read here: uvicorn applies it only when the
    request comes from a trusted local proxy (forwarded_allow_ips=127.0.0.1), so a client
    talking to the standalone port directly cannot spoof its address."""
    return request.client.host[:64] if request.client else None


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> User:
    unauthorized = AppError(401, "unauthorized", "Authentication required")
    if creds is None or creds.scheme.lower() != "bearer":
        raise unauthorized
    try:
        payload = decode_access_token(creds.credentials)
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "token_expired", "Session expired; please sign in again") from exc
    except jwt.PyJWTError as exc:
        raise unauthorized from exc
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active or user.token_version != payload.get("tv"):
        raise unauthorized
    return user


@dataclass
class AccessScope:
    user: User
    role: str
    broker_ids: set[int]
    approve_broker_ids: set[int]

    @property
    def is_super(self) -> bool:
        return self.role == SUPER_ADMIN

    def can(self, permission: str) -> bool:
        return has_permission(self.role, permission, self.user.grants or [])

    def require(self, permission: str) -> None:
        if not self.can(permission):
            raise Forbidden()

    def can_see_broker(self, broker_id: int | None) -> bool:
        if self.is_super:
            return True
        return broker_id is not None and broker_id in self.broker_ids

    def require_broker(self, broker_id: int | None, what: str = "Resource") -> None:
        """Hide existence of other brokers' data: 404 instead of 403."""
        if not self.can_see_broker(broker_id):
            raise NotFound(what)

    def require_approve(self, broker_id: int) -> None:
        if self.is_super:
            return
        if broker_id not in self.approve_broker_ids:
            raise Forbidden("You are not authorised to approve discoveries for this broker")

    def filter_brokers(self, query, column):
        if self.is_super:
            return query
        if not self.broker_ids:
            return query.filter(false())  # no brokers assigned -> empty result
        return query.filter(column.in_(self.broker_ids))


def get_scope(user: User = Depends(get_current_user)) -> AccessScope:
    return AccessScope(
        user=user,
        role=user.role.name,
        broker_ids={a.broker_id for a in user.broker_access},
        approve_broker_ids={a.broker_id for a in user.broker_access if a.can_approve},
    )


def require_perm(permission: str):
    def _dep(scope: AccessScope = Depends(get_scope)) -> AccessScope:
        scope.require(permission)
        return scope

    return _dep


@dataclass
class PageParams:
    page: int
    page_size: int
    sort: str | None
    order: str
    q: str | None


def page_params(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    sort: str | None = Query(None, max_length=64),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    q: str | None = Query(None, max_length=200),
) -> PageParams:
    return PageParams(page, page_size, sort, order, q.strip() if q else None)


def paginate(query, params: PageParams, sortable: dict, default_sort, serializer) -> dict:
    total = query.order_by(None).count()
    col = sortable.get(params.sort) if params.sort else None
    if col is None:
        col = default_sort
        order_desc = params.order == "desc" if params.sort else True
    else:
        order_desc = params.order == "desc"
    ordering = col.desc().nullslast() if order_desc else col.asc().nullsfirst()
    items = query.order_by(ordering).offset((params.page - 1) * params.page_size).limit(params.page_size).all()
    return {"items": [serializer(i) for i in items], "total": total, "page": params.page,
            "page_size": params.page_size}
