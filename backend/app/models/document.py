"""Document request models for the documents feature."""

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
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class DocumentStatus(StrEnum):
    """Status of a document request."""

    MISSING = "missing"
    REQUESTED = "requested"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class UploadedVia(StrEnum):
    """How a document was uploaded."""

    CLIENT_LINK = "client_link"
    STAFF = "staff"


class ChecklistTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A reusable checklist template."""

    __tablename__ = "checklist_templates"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "created_by_user_id"],
            ["users.firm_id", "users.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("firm_id", "id", name="uq_checklist_templates_firm_id_id"),
        CheckConstraint(
            "name IS NOT NULL AND length(btrim(name)) >= 1",
            name="ck_checklist_template_name_not_blank",
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    items: Mapped[list["ChecklistTemplateItem"]] = relationship(
        "ChecklistTemplateItem",
        back_populates="template",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class ChecklistTemplateItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An item within a checklist template."""

    __tablename__ = "checklist_template_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "template_id"],
            ["checklist_templates.firm_id", "checklist_templates.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("firm_id", "id", name="uq_checklist_template_items_firm_id_id"),
        UniqueConstraint(
            "firm_id", "template_id", "position", name="uq_template_item_position"
        ),
        CheckConstraint("position >= 1", name="ck_template_item_position_positive"),
        CheckConstraint(
            "name IS NOT NULL AND length(btrim(name)) >= 1", name="ck_template_item_name_not_blank"
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    template_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    position: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    required: Mapped[bool] = mapped_column(default=True, nullable=False)

    template: Mapped["ChecklistTemplate"] = relationship(
        "ChecklistTemplate", back_populates="items"
    )


class DocumentRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A document requested for a compliance task."""

    __tablename__ = "document_requests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "task_id"],
            ["compliance_tasks.firm_id", "compliance_tasks.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "reviewed_by_user_id"],
            ["users.firm_id", "users.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("firm_id", "id", name="uq_document_requests_firm_id_id"),
        UniqueConstraint(
            "firm_id",
            "task_id",
            "position",
            name="uq_document_request_task_position",
        ),
        CheckConstraint(
            "position >= 1", name="ck_document_request_position_positive"
        ),
        CheckConstraint(
            "name IS NOT NULL AND length(btrim(name)) >= 1",
            name="ck_document_request_name_not_blank",
        ),
        CheckConstraint(
            "review_comment IS NULL OR length(btrim(review_comment)) >= 3",
            name="ck_review_comment_min_length",
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    position: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    required: Mapped[bool] = mapped_column(default=True, nullable=False)
    status: Mapped[DocumentStatus] = mapped_column(
        Enum(DocumentStatus, name="document_status", native_enum=False),
        default=DocumentStatus.MISSING,
        nullable=False,
    )
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    uploaded_documents: Mapped[list["UploadedDocument"]] = relationship(
        "UploadedDocument",
        back_populates="request",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class UploadedDocument(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An uploaded document file."""

    __tablename__ = "uploaded_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "uploaded_by_user_id"],
            ["users.firm_id", "users.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("firm_id", "id", name="uq_uploaded_documents_firm_id_id"),
        CheckConstraint("size_bytes >= 0", name="ck_uploaded_document_size_nonneg"),
        CheckConstraint(
            "filename IS NOT NULL AND length(btrim(filename)) >= 1",
            name="ck_uploaded_document_filename_not_blank",
        ),
        CheckConstraint(
            "content_type IN ('application/pdf', 'image/jpeg', 'image/png')",
            name="ck_uploaded_document_content_type",
        ),
        CheckConstraint(
            "size_bytes <= 10485760", name="ck_uploaded_document_max_size"
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(nullable=False)
    uploaded_via: Mapped[UploadedVia] = mapped_column(
        Enum(UploadedVia, name="uploaded_via", native_enum=False), nullable=False
    )
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)

    request: Mapped["DocumentRequest"] = relationship(
        "DocumentRequest", back_populates="uploaded_documents", lazy="selectin"
    )


class DocumentRequestEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Event log for document request state transitions."""

    __tablename__ = "document_request_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "request_id"],
            ["document_requests.firm_id", "document_requests.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "actor_user_id"],
            ["users.firm_id", "users.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("firm_id", "id", name="uq_document_request_events_firm_id_id"),
        CheckConstraint(
            "from_status IS NOT NULL AND length(btrim(from_status)) >= 1",
            name="ck_doc_event_from_status_not_blank",
        ),
        CheckConstraint(
            "to_status IS NOT NULL AND length(btrim(to_status)) >= 1",
            name="ck_doc_event_to_status_not_blank",
        ),
        CheckConstraint(
            "actor_type IN ('user', 'client_link', 'system')",
            name="ck_doc_event_actor_type",
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    from_status: Mapped[str] = mapped_column(String(20), nullable=False)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)


class UploadLink(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A public upload link for a compliance task."""

    __tablename__ = "upload_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["firm_id", "task_id"],
            ["compliance_tasks.firm_id", "compliance_tasks.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["firm_id", "created_by_user_id"],
            ["users.firm_id", "users.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["firm_id", "revoked_by_user_id"],
            ["users.firm_id", "users.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("firm_id", "id", name="uq_upload_links_firm_id_id"),
        UniqueConstraint("firm_id", "token_hash", name="uq_upload_links_token_hash"),
        CheckConstraint(
            "expires_in_days BETWEEN 1 AND 30", name="ck_upload_link_expires_range"
        ),
        CheckConstraint(
            "token_hash IS NOT NULL AND length(btrim(token_hash)) >= 1",
            name="ck_upload_link_token_hash_not_blank",
        ),
    )

    firm_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # SHA-256 hex
    expires_in_days: Mapped[int] = mapped_column(default=7, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    use_count: Mapped[int] = mapped_column(default=0, nullable=False)


# Index for efficient public upload link lookups
Index("ix_upload_links_token_hash", UploadLink.token_hash, unique=False)


__all__ = [
    "DocumentStatus",
    "UploadedVia",
    "ChecklistTemplate",
    "ChecklistTemplateItem",
    "DocumentRequest",
    "UploadedDocument",
    "DocumentRequestEvent",
    "UploadLink",
]