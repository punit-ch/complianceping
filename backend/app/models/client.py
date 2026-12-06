import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.firm import Firm
    from app.models.task import ComplianceTask


class ClientType(StrEnum):
    INDIVIDUAL = "individual"
    HUF = "huf"
    PROPRIETORSHIP = "proprietorship"
    PARTNERSHIP = "partnership"
    LLP = "llp"
    COMPANY = "company"
    TRUST = "trust"
    OTHER = "other"


_TYPES_SQL = ", ".join(f"'{t.value}'" for t in ClientType)


class Client(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A person or entity the firm does compliance work for. Archived, never hard-deleted."""

    __tablename__ = "clients"
    __table_args__ = (
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
        CheckConstraint(f"client_type IN ({_TYPES_SQL})", name="client_type_valid"),
        # Child tables (compliance tasks, ...) will reference (firm_id, id) so they cannot
        # point at another firm's client.
        UniqueConstraint("firm_id", "id", name="uq_clients_firm_id_id"),
        # Composite FK: the assignee must be a user *of the same firm*. A NULL assignee skips
        # the check (MATCH SIMPLE), which is exactly what "unassigned" should mean.
        ForeignKeyConstraint(
            ["firm_id", "assigned_user_id"],
            ["users.firm_id", "users.id"],
            name="fk_clients_assignee_same_firm",
            ondelete="RESTRICT",
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    client_type: Mapped[str] = mapped_column(String(20), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    firm: Mapped["Firm"] = relationship(
        "Firm",
        foreign_keys=[firm_id],
        back_populates="clients",
        lazy="selectin",
    )
    compliance_tasks: Mapped[list["ComplianceTask"]] = relationship(
        "ComplianceTask",
        foreign_keys="[ComplianceTask.firm_id, ComplianceTask.client_id]",
        back_populates="client",
        overlaps="schedule,completed_by_user,overridden_by_user,cancelled_by_user,compliance_tasks",
        lazy="selectin",
    )
