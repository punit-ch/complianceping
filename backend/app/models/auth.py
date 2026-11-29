import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin


class AuthSession(UUIDPrimaryKeyMixin, Base):
    """A server-side login session. The browser holds a random token; we store only its hash,
    so a database leak does not hand out usable sessions."""

    __tablename__ = "sessions"
    __table_args__ = (
        # Composite FK: the session's firm must be the user's firm (enforced by the database).
        ForeignKeyConstraint(
            ["firm_id", "user_id"], ["users.firm_id", "users.id"], ondelete="CASCADE"
        ),
        CheckConstraint("expires_at > created_at", name="expires_after_created"),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    # Absolute expiry: the session dies at this moment no matter how active it is.
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LoginFailure(UUIDPrimaryKeyMixin, Base):
    """One failed login attempt, used for rate limiting. Stores a hash of the typed email
    (not the email itself) and the client IP."""

    __tablename__ = "login_failures"
    __table_args__ = (
        Index(
            "ix_login_failures_identifier_ip_time", "identifier_hash", "ip_address", "attempted_at"
        ),
        Index("ix_login_failures_ip_time", "ip_address", "attempted_at"),
    )

    identifier_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(45), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


__all__ = ["AuthSession", "LoginFailure"]
