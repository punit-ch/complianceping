import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Role(StrEnum):
    ADMIN = "admin"
    STAFF = "staff"


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A staff login belonging to exactly one firm."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'staff')", name="role_valid"),
        CheckConstraint("length(btrim(full_name)) > 0", name="full_name_not_blank"),
        # Lets child tables use a composite FK (firm_id, user_id) so a row can never
        # point at a user from a different firm. Tenant integrity enforced by the database.
        UniqueConstraint("firm_id", "id", name="uq_users_firm_id_id"),
    )

    # RESTRICT: deleting a firm that still has users must fail loudly, never cascade silently.
    firm_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("firms.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'staff'"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# Case-insensitive global uniqueness: login is by email alone, so it must identify one user.
Index("uq_users_email_lower", func.lower(User.email), unique=True)
