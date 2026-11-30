"""Requests: a user writes to their broker admin, a broker admin writes to the Modern Algos super admin.

* A request is a message, or a request for an extra right (Server Health, logs, acknowledge alerts) that the
  broker admin (or the super admin) approves or rejects.
* Every new request and every reply is also emailed to the other side; replies get "Re: <subject>".
* Nobody can see requests of a broker they do not belong to.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import AccessScope, client_ip, get_db, get_scope
from app.core.config import get_settings
from app.core.errors import BadRequest, NotFound
from app.core.permissions import BROKER_ADMIN, GRANTS, SUPER_ADMIN, USER_ROLES
from app.database.base import utcnow
from app.models import AccessRequest, Broker, RequestMessage, User, UserBrokerAccess
from app.services import email_templates as tpl
from app.services.audit import audit
from app.services.notify import admin_recipients, deliver

router = APIRouter(tags=["Requests"])

KIND_LABEL = {"MESSAGE": "Message", "PERMISSION": "Permission request"}


class RequestIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=5000)
    kind: str = Field("MESSAGE", pattern="^(MESSAGE|PERMISSION)$")
    permission: str | None = Field(None, max_length=32)
    broker_id: int | None = None
    to_user_id: int | None = None          # admins: write to one person (a broker admin or a user)


class ReplyIn(BaseModel):
    message: str = Field(min_length=1, max_length=5000)
    subject: str | None = Field(None, max_length=200)


class DecisionIn(BaseModel):
    message: str | None = Field(None, max_length=5000)


def _handles(scope: AccessScope, r: AccessRequest) -> bool:
    """May this person answer / approve the request?"""
    if r.to_role == "USER":
        return r.to_user_id == scope.user.id
    if scope.is_super:
        return True
    return scope.role == BROKER_ADMIN and r.to_role == BROKER_ADMIN and r.broker_id in scope.broker_ids


def _visible(scope: AccessScope, r: AccessRequest) -> bool:
    return r.user_id == scope.user.id or _handles(scope, r)


def _get(db: Session, scope: AccessScope, rid: int) -> AccessRequest:
    r = db.get(AccessRequest, rid)
    if r is None or not _visible(scope, r):
        raise NotFound("Request")
    return r


def _handler_emails(db: Session, r: AccessRequest) -> list[str]:
    """Who is told about a new request (or a requester's reply)."""
    if r.to_role == "USER":
        u = db.get(User, r.to_user_id) if r.to_user_id else None
        return [u.email] if u and u.email and u.is_active else []
    q = db.query(User).filter(User.is_active.is_(True), User.email.isnot(None))
    if r.to_role == BROKER_ADMIN:
        admins = [u for u in q.join(UserBrokerAccess, UserBrokerAccess.user_id == User.id)
                  .filter(UserBrokerAccess.broker_id == r.broker_id).all() if u.role.name == BROKER_ADMIN]
        emails = [u.email for u in admins]
        if emails:
            return emails
    emails = [u.email for u in q.all() if u.role.name == SUPER_ADMIN]
    return emails or admin_recipients(db)


def _requester_email(db: Session, r: AccessRequest) -> list[str]:
    u = db.get(User, r.user_id) if r.user_id else None
    return [u.email] if u and u.email and u.is_active else []


def _mail(db: Session, r: AccessRequest, sender: User, subject: str, body: str, to: list[str], reply: bool) -> str:
    broker = db.get(Broker, r.broker_id) if r.broker_id else None
    who = sender.full_name or sender.username
    kind = KIND_LABEL[r.kind] + (f": {GRANTS[r.permission][1]}" if r.kind == "PERMISSION" and r.permission in GRANTS else "")
    s, html, text = tpl.request_email(subject=subject, sender=who, broker=broker.name if broker else None, body=body,
                                      kind_label=kind, status=r.status, link=None, now=datetime.now(timezone.utc),
                                      tz=get_settings().app_timezone, reply=reply)
    n = deliver(db, kind="REQUEST", subject=s, html=html, text=text, recipients=to,
                broker_code=broker.code if broker else None, audience="ADMIN", details={"request_id": r.id})
    return n.status


def _to_label(db: Session, r: AccessRequest, broker) -> str:
    if r.to_role == "USER":
        u = db.get(User, r.to_user_id) if r.to_user_id else None
        return (u.full_name or u.username) if u else "a user"
    return "Modern Algos admin" if r.to_role == SUPER_ADMIN else (f"{broker.name} admin" if broker else "Broker admin")


def _out(db: Session, r: AccessRequest, scope: AccessScope, full: bool = False) -> dict:
    broker = db.get(Broker, r.broker_id) if r.broker_id else None
    d = {"id": r.id, "subject": r.subject, "kind": r.kind, "permission": r.permission,
         "permission_label": GRANTS[r.permission][1] if r.permission in GRANTS else None,
         "status": r.status, "from": r.username, "mine": r.user_id == scope.user.id,
         "to": _to_label(db, r, broker),
         "broker": {"id": broker.id, "code": broker.code, "name": broker.name} if broker else None,
         "can_handle": _handles(scope, r) and r.user_id != scope.user.id,
         "created_at": r.created_at.isoformat() if r.created_at else None,
         "updated_at": r.updated_at.isoformat() if r.updated_at else None,
         "messages": len(r.messages),
         "last": (r.messages[-1].body[:140] if r.messages else "")}
    if full:
        d["thread"] = [{"id": m.id, "from": m.username, "subject": m.subject, "body": m.body,
                        "mine": m.user_id == scope.user.id, "created_at": m.created_at.isoformat()} for m in r.messages]
    return d


@router.get("/requests", summary="Requests sent to me (inbox) or sent by me")
def list_requests(box: str = Query("inbox", pattern="^(inbox|sent)$"), status: str | None = Query(None, max_length=16),
                  scope: AccessScope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(AccessRequest)
    mine = AccessRequest.to_user_id == scope.user.id
    not_own = or_(AccessRequest.user_id.is_(None), AccessRequest.user_id != scope.user.id)
    if box == "sent":
        q = q.filter(AccessRequest.user_id == scope.user.id)
    elif scope.is_super:
        q = q.filter(not_own, or_(AccessRequest.to_role != "USER", mine))
    elif scope.role == BROKER_ADMIN:
        q = q.filter(not_own, or_(mine, (AccessRequest.to_role == BROKER_ADMIN) & AccessRequest.broker_id.in_(scope.broker_ids or {-1})))
    else:
        q = q.filter(mine)
    if status:
        q = q.filter(AccessRequest.status == status.upper())
    rows = q.order_by(AccessRequest.updated_at.desc()).limit(300).all()
    return {"items": [_out(db, r, scope) for r in rows]}


@router.get("/requests/summary", summary="How many requests wait for me")
def requests_summary(scope: AccessScope = Depends(get_scope), db: Session = Depends(get_db)):
    items = list_requests("inbox", "OPEN", scope, db)["items"]
    return {"waiting": len(items), "can_receive": True, "to": _target_label(db, scope),
            "can_write_to_people": scope.is_super or scope.role == BROKER_ADMIN}


@router.get("/requests/people", summary="Who an admin can write to")
def request_people(scope: AccessScope = Depends(get_scope), db: Session = Depends(get_db)):
    if not (scope.is_super or scope.role == BROKER_ADMIN):
        return {"items": []}
    out = []
    for u in db.query(User).filter(User.is_active.is_(True), User.id != scope.user.id).order_by(User.username).all():
        ids = {a.broker_id for a in u.broker_access}
        if not scope.is_super and not (u.role.name in USER_ROLES and ids and ids <= scope.broker_ids):
            continue
        names = [b.name for b in db.query(Broker).filter(Broker.id.in_(ids or {-1})).order_by(Broker.name)]
        role = {"SUPER_ADMIN": "Modern Algos admin", "BROKER_ADMIN": "Broker admin"}.get(u.role.name, "User")
        out.append({"id": u.id, "name": u.full_name or u.username, "username": u.username, "role": role,
                    "brokers": names, "has_email": bool(u.email)})
    return {"items": out}


def _target_label(db: Session, scope: AccessScope) -> str | None:
    if scope.is_super:
        return None
    if scope.role == BROKER_ADMIN:
        return "Modern Algos admin"
    b = db.get(Broker, min(scope.broker_ids)) if scope.broker_ids else None
    return f"{b.name} admin" if b else "your broker admin"


@router.get("/requests/{rid}", summary="One request with all its messages")
def get_request(rid: int, scope: AccessScope = Depends(get_scope), db: Session = Depends(get_db)):
    return _out(db, _get(db, scope, rid), scope, full=True)


@router.post("/requests", status_code=201, summary="Send a request to my admin (users) or to Modern Algos (broker admins)")
def create_request(body: RequestIn, request: Request, scope: AccessScope = Depends(get_scope), db: Session = Depends(get_db)):
    to_user = None
    if body.to_user_id is not None:
        people = {p["id"] for p in request_people(scope, db)["items"]}
        if body.to_user_id not in people:
            raise BadRequest("You can write only to the people you manage")
        if body.kind != "MESSAGE":
            raise BadRequest("Write a message (access is approved from Users & Access)")
        to_user = db.get(User, body.to_user_id)
    if to_user is not None:
        to_role = "USER"
    elif scope.is_super:
        raise BadRequest("Choose who to write to")
    elif scope.role in USER_ROLES:
        to_role = BROKER_ADMIN
    elif scope.role == BROKER_ADMIN:
        to_role = SUPER_ADMIN
    else:
        raise BadRequest("Your account cannot send requests")
    if to_user is not None:
        tb = sorted(a.broker_id for a in to_user.broker_access)
        body.broker_id = None
        broker_id = tb[0] if tb else None
    elif body.broker_id is not None:
        if body.broker_id not in scope.broker_ids:
            raise BadRequest("Choose one of your own brokers")
        broker_id = body.broker_id
    else:
        broker_id = min(scope.broker_ids) if scope.broker_ids else None
    if to_role == BROKER_ADMIN and broker_id is None:
        raise BadRequest("Your account is not linked to a broker yet - ask Modern Algos to link it")
    permission = None
    if body.kind == "PERMISSION":
        if scope.role not in USER_ROLES:
            raise BadRequest("Only users ask for extra rights")
        if body.permission not in GRANTS:
            raise BadRequest("Choose which right you are asking for")
        if body.permission in (scope.user.grants or []):
            raise BadRequest("You already have this right")
        permission = body.permission
    now = utcnow()
    r = AccessRequest(user_id=scope.user.id, username=scope.user.username, broker_id=broker_id, to_role=to_role,
                      to_user_id=to_user.id if to_user is not None else None,
                      kind=body.kind, permission=permission, subject=body.subject.strip(), status="OPEN",
                      created_at=now, updated_at=now)
    r.messages.append(RequestMessage(user_id=scope.user.id, username=scope.user.username, subject=r.subject,
                                     body=body.message.strip(), created_at=now))
    db.add(r)
    db.flush()
    mail = _mail(db, r, scope.user, r.subject, body.message.strip(), _handler_emails(db, r), reply=False)
    audit(db, scope.user, "request.create", "request", str(r.id), {"kind": r.kind, "permission": permission},
          client_ip(request))
    db.commit()
    return {**_out(db, r, scope, full=True), "mail": mail}


def _add_message(db: Session, scope: AccessScope, r: AccessRequest, subject: str, text: str) -> None:
    now = utcnow()
    r.messages.append(RequestMessage(user_id=scope.user.id, username=scope.user.username, subject=subject[:200],
                                     body=text, created_at=now))
    r.updated_at = now


def _re(subject: str) -> str:
    return subject if subject.lower().startswith("re:") else f"Re: {subject}"


@router.post("/requests/{rid}/reply", summary="Reply (the subject is 'Re: <request subject>' unless given)")
def reply_request(rid: int, body: ReplyIn, request: Request, scope: AccessScope = Depends(get_scope),
                  db: Session = Depends(get_db)):
    r = _get(db, scope, rid)
    if r.status == "CLOSED":
        raise BadRequest("This request is closed")
    subject = (body.subject or "").strip() or _re(r.subject)
    handler = _handles(scope, r) and r.user_id != scope.user.id
    _add_message(db, scope, r, subject, body.message.strip())
    if handler:
        if r.status == "OPEN":
            r.status = "ANSWERED"
        to = _requester_email(db, r)
    else:
        r.status = "OPEN" if r.status in ("ANSWERED", "OPEN") else r.status
        to = _handler_emails(db, r)
    db.flush()
    mail = _mail(db, r, scope.user, subject, body.message.strip(), to, reply=True)
    audit(db, scope.user, "request.reply", "request", str(r.id), {}, client_ip(request))
    db.commit()
    return {**_out(db, r, scope, full=True), "mail": mail}


def _decide(db: Session, scope: AccessScope, rid: int, approve: bool, note: str | None, request: Request) -> dict:
    r = _get(db, scope, rid)
    if not _handles(scope, r) or r.user_id == scope.user.id:
        raise NotFound("Request")
    if r.kind != "PERMISSION":
        raise BadRequest("This request is a message - reply to it instead")
    if r.status in ("APPROVED", "REJECTED", "CLOSED"):
        raise BadRequest(f"This request is already {r.status.lower()}")
    label = GRANTS[r.permission][1] if r.permission in GRANTS else r.permission
    if approve:
        u = db.get(User, r.user_id) if r.user_id else None
        if u is None or u.role.name not in USER_ROLES:
            raise BadRequest("The user no longer exists or is not a broker user")
        u.grants = sorted(set(u.grants or []) | {r.permission})
    r.status = "APPROVED" if approve else "REJECTED"
    text = (note or "").strip() or (f"Approved: {label}." if approve else f"Not approved: {label}.")
    subject = _re(r.subject)
    _add_message(db, scope, r, subject, text)
    db.flush()
    mail = _mail(db, r, scope.user, subject, text, _requester_email(db, r), reply=True)
    audit(db, scope.user, "request.approve" if approve else "request.reject", "request", str(r.id),
          {"user": r.username, "permission": r.permission}, client_ip(request))
    db.commit()
    return {**_out(db, r, scope, full=True), "mail": mail}


@router.post("/requests/{rid}/approve", summary="Approve a permission request (gives the user that right)")
def approve_request(rid: int, body: DecisionIn, request: Request, scope: AccessScope = Depends(get_scope),
                    db: Session = Depends(get_db)):
    return _decide(db, scope, rid, True, body.message, request)


@router.post("/requests/{rid}/reject", summary="Reject a permission request")
def reject_request(rid: int, body: DecisionIn, request: Request, scope: AccessScope = Depends(get_scope),
                   db: Session = Depends(get_db)):
    return _decide(db, scope, rid, False, body.message, request)


@router.post("/requests/{rid}/close", summary="Close a request (no more replies)")
def close_request(rid: int, request: Request, scope: AccessScope = Depends(get_scope), db: Session = Depends(get_db)):
    r = _get(db, scope, rid)
    r.status = "CLOSED"
    r.updated_at = utcnow()
    audit(db, scope.user, "request.close", "request", str(r.id), {}, client_ip(request))
    db.commit()
    return _out(db, r, scope, full=True)
