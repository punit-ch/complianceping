"""Reminder models for the reminders feature."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ReminderStatus(StrEnum):
    """Status of a reminder."""

    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ReminderRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A rule defining when reminders should be sent for a compliance type."""

    __tablename__ = "reminder_rules"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "compliance_type_id"],
            ["compliance_types.firm_id", "compliance_types.id"],
            ondelete="CASCADE",
        ),
        # email_template_id column reserved for future email_templates feature
        # FK will be added when email_templates table is created
        UniqueConstraint("firm_id", "id", name="uq_reminder_rules_firm_id_id"),
        CheckConstraint(
            "name IS NOT NULL AND length(btrim(name)) >= 1",
            name="ck_reminder_rule_name_not_blank",
        ),
        CheckConstraint(
            "days_before_due >= 0", name="ck_reminder_rule_days_before_due_nonneg"
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    compliance_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    days_before_due: Mapped[int] = mapped_column(
        server_default=text("0"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        server_default=text("true"), nullable=False
    )
    email_template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )


class Reminder(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A scheduled reminder for a specific task."""

    __tablename__ = "reminders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "task_id"],
            ["compliance_tasks.firm_id", "compliance_tasks.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "rule_id"],
            ["reminder_rules.firm_id", "reminder_rules.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "last_sent_by_user_id"],
            ["users.firm_id", "users.id"],
            ondelete="SET NULL",
        ),
        UniqueConstraint("firm_id", "id", name="uq_reminders_firm_id_id"),
        UniqueConstraint("firm_id", "dedupe_key", name="uq_reminders_dedupe_key"),
        CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'cancelled')",
            name="ck_reminder_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_reminder_attempts_nonneg"),
        CheckConstraint("max_attempts >= 1", name="ck_reminder_max_attempts_positive"),
        Index("ix_reminders_status_scheduled_for", "status", "scheduled_for"),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    dedupe_key: Mapped[str] = mapped_column(String(100), nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    status: Mapped[ReminderStatus] = mapped_column(
        Enum(ReminderStatus, name="reminder_status", native_enum=False),
        server_default=text("'pending'"),
        nullable=False,
    )
    attempts: Mapped[int] = mapped_column(server_default=text("0"), nullable=False)
    max_attempts: Mapped[int] = mapped_column(server_default=text("3"), nullable=False)
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_sent_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancelled_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )


__all__ = [
    "ReminderStatus",
    "ReminderRule",
    "Reminder",
]