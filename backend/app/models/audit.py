import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class AuditLog(UUIDPrimaryKeyMixin, Base):
    """Append-only record of important actions. Rows are never updated by application code."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        # The acting user must belong to the same firm as the log entry.
        ForeignKeyConstraint(
            ["firm_id", "actor_user_id"], ["users.firm_id", "users.id"], ondelete="RESTRICT"
        ),
        CheckConstraint("actor_type IN ('user', 'system', 'client_link')", name="actor_type_valid"),
        CheckConstraint("length(btrim(action)) > 0", name="action_not_blank"),
        Index("ix_audit_logs_firm_id_created_at", "firm_id", "created_at"),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    actor_type: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'user'")
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)  # e.g. "user.created"
    entity_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Named "details" because "metadata" is reserved by SQLAlchemy's declarative base.
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    # clock_timestamp(), not now(): now() is frozen at the start of the transaction, so several
    # entries written in one request would share a timestamp and lose their real order.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )
