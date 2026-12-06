import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.client import Client
    from app.models.compliance import ComplianceSchedule
    from app.models.user import User


class ComplianceTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One client's obligation for one period of one compliance type.

    Status (upcoming / due soon / overdue / completed) is NOT stored. It is derived from the
    effective due date and "today" in the firm's timezone, so it can never go stale. The only
    stored facts are when the task was completed and any due-date override with its reason.
    """

    __tablename__ = "compliance_tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "client_id"], ["clients.firm_id", "clients.id"], ondelete="RESTRICT"
        ),
        ForeignKeyConstraint(
            ["firm_id", "schedule_id"],
            ["compliance_schedules.firm_id", "compliance_schedules.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["firm_id", "completed_by_user_id"],
            ["users.firm_id", "users.id"],
            name="fk_compliance_tasks_completed_by_same_firm",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["firm_id", "overridden_by_user_id"],
            ["users.firm_id", "users.id"],
            name="fk_compliance_tasks_overridden_by_same_firm",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["firm_id", "cancelled_by_user_id"],
            ["users.firm_id", "users.id"],
            name="fk_compliance_tasks_cancelled_by_same_firm",
            ondelete="RESTRICT",
        ),
        # No duplicate task for the same client and period, enforced by the database.
        UniqueConstraint("firm_id", "client_id", "schedule_id", name="uq_tasks_client_schedule"),
        UniqueConstraint("firm_id", "id", name="uq_compliance_tasks_firm_id_id"),
        # An override and its reason always travel together, and the reason is never blank.
        CheckConstraint(
            "(due_date_override IS NULL) = (override_reason IS NULL)", name="override_has_reason"
        ),
        CheckConstraint(
            "(due_date_override IS NULL) = (overridden_by_user_id IS NULL)",
            name="override_has_actor",
        ),
        CheckConstraint(
            "override_reason IS NULL OR length(btrim(override_reason)) >= 3",
            name="reason_not_blank",
        ),
        CheckConstraint(
            "due_date_override IS NULL OR "
            "due_date_override BETWEEN DATE '2000-01-01' AND DATE '2100-12-31'",
            name="override_date_range",
        ),
        # Completion and who completed it travel together too.
        CheckConstraint(
            "(completed_at IS NULL) = (completed_by_user_id IS NULL)", name="completion_has_actor"
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    client_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    schedule_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    due_date_override: Mapped[date | None] = mapped_column(Date, nullable=True)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    overridden_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    overridden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    # Relationships for easy access in services
    client: Mapped["Client"] = relationship(
        "Client",
        foreign_keys="[ComplianceTask.firm_id, ComplianceTask.client_id]",
        back_populates="compliance_tasks",
        overlaps="schedule,completed_by_user,overridden_by_user,cancelled_by_user",
        lazy="selectin",
    )
    schedule: Mapped["ComplianceSchedule"] = relationship(
        "ComplianceSchedule",
        foreign_keys="[ComplianceTask.firm_id, ComplianceTask.schedule_id]",
        back_populates="compliance_tasks",
        overlaps="client,completed_by_user,overridden_by_user,cancelled_by_user",
        lazy="selectin",
    )
    # compliance_type accessed via schedule.compliance_type (viewonly, no direct FK)
    assigned_user: Mapped["User"] = relationship(
        "User",
        secondary="clients",
        primaryjoin=(
            "and_(ComplianceTask.firm_id == Client.firm_id, "
            "ComplianceTask.client_id == Client.id)"
        ),
        secondaryjoin=(
            "and_(Client.firm_id == User.firm_id, "
            "Client.assigned_user_id == User.id)"
        ),
        viewonly=True,
        lazy="selectin",
    )
    completed_by_user: Mapped["User"] = relationship(
        "User",
        foreign_keys="[ComplianceTask.firm_id, ComplianceTask.completed_by_user_id]",
        back_populates="completed_tasks",
        overlaps="client,schedule,overridden_by_user,cancelled_by_user",
        lazy="selectin",
    )
    overridden_by_user: Mapped["User"] = relationship(
        "User",
        foreign_keys="[ComplianceTask.firm_id, ComplianceTask.overridden_by_user_id]",
        back_populates="overridden_tasks",
        overlaps="client,schedule,completed_by_user,cancelled_by_user",
        lazy="selectin",
    )
    cancelled_by_user: Mapped["User"] = relationship(
        "User",
        foreign_keys="[ComplianceTask.firm_id, ComplianceTask.cancelled_by_user_id]",
        back_populates="cancelled_tasks",
        overlaps="client,schedule,completed_by_user,overridden_by_user",
        lazy="selectin",
    )


__all__ = ["ComplianceTask"]
