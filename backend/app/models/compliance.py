import uuid
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.task import ComplianceTask


class Frequency(StrEnum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"
    ONE_OFF = "one_off"


_FREQ_SQL = ", ".join(f"'{f.value}'" for f in Frequency)


class ComplianceType(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A kind of recurring obligation a firm tracks (defined by the firm, never hard-coded)."""

    __tablename__ = "compliance_types"
    __table_args__ = (
        CheckConstraint(f"frequency IN ({_FREQ_SQL})", name="frequency_valid"),
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
        CheckConstraint("code ~ '^[a-z0-9][a-z0-9_-]{1,31}$'", name="code_format"),
        UniqueConstraint("firm_id", "id", name="uq_compliance_types_firm_id_id"),
        UniqueConstraint("firm_id", "code", name="uq_compliance_types_firm_id_code"),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)  # immutable once created
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    frequency: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # Sample data created by the demo seed command. Shown with a banner; never a real deadline.
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    # Relationship to schedules
    schedules: Mapped[list["ComplianceSchedule"]] = relationship(
        "ComplianceSchedule",
        foreign_keys="[ComplianceSchedule.firm_id, ComplianceSchedule.compliance_type_id]",
        back_populates="compliance_type",
        lazy="selectin",
    )


class ComplianceSchedule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One period of one compliance type, with the due date a person entered for it."""

    __tablename__ = "compliance_schedules"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "compliance_type_id"],
            ["compliance_types.firm_id", "compliance_types.id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint("period_end >= period_start", name="period_order"),
        # Catches typos such as a due date in the year 2062 or 0026.
        CheckConstraint(
            "due_date BETWEEN DATE '2000-01-01' AND DATE '2100-12-31'", name="due_date_range"
        ),
        CheckConstraint("length(btrim(label)) > 0", name="label_not_blank"),
        UniqueConstraint("firm_id", "id", name="uq_compliance_schedules_firm_id_id"),
        # One row per (type, period): tasks can then be unique per (client, schedule).
        UniqueConstraint(
            "firm_id", "compliance_type_id", "period_key", name="uq_schedules_type_period"
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    compliance_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    period_key: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # e.g. "2026-09", "FY2026-27"
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Where the due date came from (notification, circular, ...). Encourages verification.
    source_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    # Relationship to tasks
    compliance_tasks: Mapped[list["ComplianceTask"]] = relationship(
        "ComplianceTask",
        foreign_keys="[ComplianceTask.firm_id, ComplianceTask.schedule_id]",
        back_populates="schedule",
        overlaps="client,completed_by_user,overridden_by_user,cancelled_by_user,compliance_tasks",
        lazy="selectin",
    )
    compliance_type: Mapped["ComplianceType"] = relationship(
        "ComplianceType",
        foreign_keys="[ComplianceSchedule.firm_id, ComplianceSchedule.compliance_type_id]",
        back_populates="schedules",
        lazy="selectin",
    )


class ClientComplianceType(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """States that a compliance type applies to a client (clients differ in what applies)."""

    __tablename__ = "client_compliance_types"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "client_id"], ["clients.firm_id", "clients.id"], ondelete="RESTRICT"
        ),
        ForeignKeyConstraint(
            ["firm_id", "compliance_type_id"],
            ["compliance_types.firm_id", "compliance_types.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "firm_id", "client_id", "compliance_type_id", name="uq_client_compliance_types_pair"
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    client_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    compliance_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
