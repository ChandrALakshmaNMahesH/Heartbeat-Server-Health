from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, PageParams, client_ip, get_db, page_params, paginate, require_perm
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.permissions import (GRANTS, P_AUDIT_READ, P_USERS_MANAGE, ROLE_DESCRIPTIONS, ROLE_PERMISSIONS, SUPER_ADMIN,
                                  USER_ROLES)
from app.core.security import hash_password, password_problems
from app.models import AuditLog, Broker, Role, User, UserBrokerAccess
from app.schemas import serializers as ser
from app.schemas.common import UserIn, UserUpdate
from app.services.audit import audit

router = APIRouter(tags=["Users & Audit"])


# A broker admin manages only the users (OPERATOR / VIEWER) of their own brokers; the super admin manages everyone.
def _in_reach(scope: AccessScope, user: User) -> bool:
    if scope.is_super:
        return True
    ids = {a.broker_id for a in user.broker_access}
    return user.role.name in USER_ROLES and bool(ids) and ids <= scope.broker_ids


def _get_in_reach(db: Session, scope: AccessScope, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None or not _in_reach(scope, user):
        raise NotFound("User")
    return user


def _check_for_broker_admin(scope: AccessScope, role: str | None, access: list[dict] | None) -> None:
    if scope.is_super:
        return
    if role is not None and role not in USER_ROLES:
        raise BadRequest("A broker admin can only create users (Operator or Viewer)")
    if access is not None:
        ids = set()
        for a in access:
            try:
                ids.add(int(a["broker_id"]))
            except (KeyError, TypeError, ValueError) as exc:
                raise BadRequest("broker_access items need broker_id") from exc
        if not ids or not ids <= scope.broker_ids:
            raise BadRequest("Choose at least one of your own brokers")
        for a in access:
            a["can_approve"] = False


def _grants(value: list | None) -> list[str]:
    out = sorted({str(g) for g in value or []})
    bad = [g for g in out if g not in GRANTS]
    if bad:
        raise BadRequest("Unknown rights: " + ", ".join(bad))
    return out


def _set_access(db: Session, user: User, access: list[dict]) -> None:
    ids = set()
    rows = []
    for item in access:
        try:
            bid = int(item["broker_id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise BadRequest("broker_access items need broker_id") from exc
        if bid in ids:
            continue
        if db.get(Broker, bid) is None:
            raise BadRequest(f"Broker {bid} does not exist")
        ids.add(bid)
        rows.append(UserBrokerAccess(broker_id=bid, can_approve=bool(item.get("can_approve", False))))
    user.broker_access.clear()
    db.flush()
    user.broker_access.extend(rows)


@router.get("/roles")
def roles(scope: AccessScope = Depends(require_perm(P_USERS_MANAGE)), db: Session = Depends(get_db)):
    return [{"id": r.id, "name": r.name, "description": ROLE_DESCRIPTIONS.get(r.name, r.description),
             "permissions": sorted(ROLE_PERMISSIONS.get(r.name, set()))} for r in db.query(Role).order_by(Role.id)
            if scope.is_super or r.name in USER_ROLES]


@router.get("/grants", summary="Extra rights an admin can approve for a user")
def grants(scope: AccessScope = Depends(require_perm(P_USERS_MANAGE))):
    return [{"name": k, "description": v[1]} for k, v in GRANTS.items()]


@router.get("/users")
def list_users(p: PageParams = Depends(page_params), scope: AccessScope = Depends(require_perm(P_USERS_MANAGE)),
               db: Session = Depends(get_db)):
    q = db.query(User)
    if not scope.is_super:
        reach = [u.id for u in db.query(User).all() if _in_reach(scope, u)]
        q = q.filter(User.id.in_(reach or [-1]))
    if p.q:
        like = f"%{p.q}%"
        q = q.filter(or_(User.username.ilike(like), User.email.ilike(like), User.full_name.ilike(like)))
    return paginate(q, p, {"username": User.username, "created_at": User.created_at,
                           "last_login_at": User.last_login_at}, User.username, ser.user)


@router.post("/users", status_code=201)
def create_user(body: UserIn, request: Request, scope: AccessScope = Depends(require_perm(P_USERS_MANAGE)),
                db: Session = Depends(get_db)):
    _check_for_broker_admin(scope, body.role, body.broker_access)
    if db.query(User).filter(User.username == body.username).first():
        raise Conflict("Username already exists")
    problems = password_problems(body.password)
    if problems:
        raise BadRequest("Password " + "; ".join(problems))
    role = db.query(Role).filter(Role.name == body.role).one()
    user = User(username=body.username, email=body.email, full_name=body.full_name,
                password_hash=hash_password(body.password), role_id=role.id, is_active=body.is_active,
                must_change_password=True, grants=_grants(body.grants) if body.role in USER_ROLES else [])
    db.add(user)
    db.flush()
    _set_access(db, user, body.broker_access)
    db.flush()
    db.refresh(user)
    audit(db, scope.user, "user.create", "user", user.id, {"username": user.username, "role": body.role},
          client_ip(request))
    return ser.user(user)


@router.get("/users/{user_id}")
def get_user(user_id: int, scope: AccessScope = Depends(require_perm(P_USERS_MANAGE)), db: Session = Depends(get_db)):
    user = _get_in_reach(db, scope, user_id)
    return ser.user(user)


@router.put("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, request: Request,
                scope: AccessScope = Depends(require_perm(P_USERS_MANAGE)), db: Session = Depends(get_db)):
    user = _get_in_reach(db, scope, user_id)
    _check_for_broker_admin(scope, body.role, body.broker_access)
    changes: dict = {}
    if body.grants is not None:
        g = _grants(body.grants)
        if g != sorted(user.grants or []):
            user.grants = g
            changes["grants"] = g
    if body.role is not None and body.role != user.role.name:
        if user.id == scope.user.id and body.role != SUPER_ADMIN:
            raise BadRequest("You cannot remove your own Super Admin role")
        user.role_id = db.query(Role).filter(Role.name == body.role).one().id
        user.token_version += 1
        changes["role"] = body.role
    if body.is_active is not None and body.is_active != user.is_active:
        if user.id == scope.user.id and not body.is_active:
            raise BadRequest("You cannot deactivate your own account")
        user.is_active = body.is_active
        user.token_version += 1
        changes["is_active"] = body.is_active
    if body.email is not None:
        user.email = body.email
    if body.full_name is not None:
        user.full_name = body.full_name
    if body.password:
        problems = password_problems(body.password)
        if problems:
            raise BadRequest("Password " + "; ".join(problems))
        user.password_hash = hash_password(body.password)
        user.must_change_password = user.id != scope.user.id
        user.token_version += 1
        changes["password_reset"] = True
    if body.unlock:
        user.locked_until = None
        user.failed_login_attempts = 0
        changes["unlocked"] = True
    if body.broker_access is not None:
        _set_access(db, user, body.broker_access)
        changes["broker_access"] = body.broker_access
    db.flush()
    db.refresh(user)
    audit(db, scope.user, "user.update", "user", user.id, changes, client_ip(request))
    return ser.user(user)


@router.delete("/users/{user_id}")
def delete_user(user_id: int, request: Request, scope: AccessScope = Depends(require_perm(P_USERS_MANAGE)),
                db: Session = Depends(get_db)):
    user = _get_in_reach(db, scope, user_id)
    if user.id == scope.user.id:
        raise BadRequest("You cannot delete your own account")
    audit(db, scope.user, "user.delete", "user", user.id, {"username": user.username}, client_ip(request))
    db.delete(user)
    return {"message": "User deleted"}


@router.get("/audit-logs")
def audit_logs(
    p: PageParams = Depends(page_params),
    action: str | None = Query(None, max_length=64),
    entity_type: str | None = Query(None, max_length=64),
    username: str | None = Query(None, max_length=64),
    scope: AccessScope = Depends(require_perm(P_AUDIT_READ)),
    db: Session = Depends(get_db),
):
    q = db.query(AuditLog)
    if action:
        q = q.filter(AuditLog.action.ilike(f"%{action}%"))
    if entity_type:
        q = q.filter(AuditLog.entity_type == entity_type)
    if username:
        q = q.filter(AuditLog.username == username)
    if p.q:
        q = q.filter(or_(AuditLog.action.ilike(f"%{p.q}%"), AuditLog.username.ilike(f"%{p.q}%"),
                         AuditLog.entity_id == p.q))
    return paginate(q, p, {"created_at": AuditLog.created_at, "action": AuditLog.action}, AuditLog.created_at,
                    ser.audit_log)
