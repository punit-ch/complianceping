from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.client import Client


class Firm(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A tenant: one CA firm. Every tenant-owned table carries a firm_id pointing here."""

    __tablename__ = "firms"
    __table_args__ = (
        CheckConstraint("length(btrim(name)) > 0", name="name_not_blank"),
        CheckConstraint("due_soon_days BETWEEN 1 AND 90", name="due_soon_days_range"),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # IANA zone used to interpret date-only deadlines and to schedule reminders.
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default=text("'Asia/Kolkata'")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # A task counts as "due soon" when it is due within this many days (and not yet overdue).
    due_soon_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("7"))

    # Relationships
    clients: Mapped[list["Client"]] = relationship(
        "Client",
        foreign_keys="Client.firm_id",
        back_populates="firm",
        lazy="selectin",
    )
