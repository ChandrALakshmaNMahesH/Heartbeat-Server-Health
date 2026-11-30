from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import redact
from app.models import AuditLog, User


def audit(
    db: Session,
    user: User | None,
    action: str,
    entity_type: str | None = None,
    entity_id: Any = None,
    details: dict | None = None,
    ip: str | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            username=user.username if user else "system",
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            details=redact(details or {}),
            ip_address=ip,
        )
    )
