import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import redact
from app.models import AuditLog


def record_audit(
    db: Session,
    *,
    firm_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    action: str,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
    actor_type: str = "user",
) -> AuditLog:
    """Add an audit row in the caller's transaction, so the action and its record commit (or
    roll back) together. `details` is passed through the same redaction used for logs, so a
    password or token can never be stored by accident."""
    entry = AuditLog(
        firm_id=firm_id,
        actor_user_id=actor_user_id,
        actor_type=actor_type,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=redact(details or {}),
    )
    db.add(entry)
    db.flush()
    return entry
