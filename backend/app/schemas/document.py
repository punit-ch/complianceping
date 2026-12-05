"""Pydantic schemas for the document requests feature."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.base import FirmScopedSchema, TimestampedSchema

# Type aliases
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
NameStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
DescriptionStr = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=5000)]
FilenameStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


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


class UploadLinkRole(StrEnum):
    """Role of the upload link (for future extensibility)."""

    GENERAL = "general"


# Checklist Template Schemas
class ChecklistTemplateItemBase(BaseModel):
    """Base schema for checklist template items."""

    position: Annotated[int, Field(ge=1)]
    name: NameStr
    description: DescriptionStr = None
    required: bool = True


class ChecklistTemplateItemCreate(ChecklistTemplateItemBase):
    """Schema for creating a checklist template item."""

    model_config = ConfigDict(extra="forbid")


class ChecklistTemplateItemUpdate(BaseModel):
    """Schema for updating a checklist template item."""

    position: Annotated[int | None, Field(ge=1)] = None
    name: NameStr | None = None
    description: DescriptionStr = None
    required: bool | None = None

    model_config = ConfigDict(extra="forbid")


class ChecklistTemplateItemRead(ChecklistTemplateItemBase, FirmScopedSchema, TimestampedSchema):
    """Schema for reading a checklist template item."""

    id: UUID
    template_id: UUID

    model_config = ConfigDict(from_attributes=True)


class ChecklistTemplateBase(BaseModel):
    """Base schema for checklist templates."""

    name: NameStr
    description: DescriptionStr = None


class ChecklistTemplateCreate(ChecklistTemplateBase):
    """Schema for creating a checklist template."""

    items: Annotated[list[ChecklistTemplateItemCreate], Field(min_length=1, max_length=100)]

    model_config = ConfigDict(extra="forbid")

    @field_validator("items")
    @classmethod
    def validate_unique_positions(
        cls, v: list[ChecklistTemplateItemCreate]
    ) -> list[ChecklistTemplateItemCreate]:
        """Ensure item positions are unique within the template."""
        positions = [item.position for item in v]
        if len(positions) != len(set(positions)):
            raise ValueError("Duplicate positions are not allowed")
        return v


class ChecklistTemplateUpdate(BaseModel):
    """Schema for updating a checklist template."""

    name: NameStr | None = None
    description: DescriptionStr = None
    items: (
        Annotated[list[ChecklistTemplateItemCreate], Field(min_length=1, max_length=100)] | None
    ) = None

    model_config = ConfigDict(extra="forbid")


class ChecklistTemplateRead(ChecklistTemplateBase, FirmScopedSchema, TimestampedSchema):
    """Schema for reading a checklist template."""

    id: UUID
    created_by_user_id: UUID
    items: list[ChecklistTemplateItemRead] = []

    model_config = ConfigDict(from_attributes=True)


class ChecklistTemplateListItem(ChecklistTemplateRead):
    """Lightweight checklist template for list views."""

    items: list[ChecklistTemplateItemRead] = Field(default_factory=list)
    item_count: Annotated[int, Field(ge=0)] = 0

    model_config = ConfigDict(from_attributes=True)


# Document Request Schemas
class DocumentRequestBase(BaseModel):
    """Base schema for document requests."""

    position: Annotated[int, Field(ge=1)]
    name: NameStr
    description: DescriptionStr = None
    required: bool = True


class DocumentRequestCreate(DocumentRequestBase):
    """Schema for creating a document request."""

    model_config = ConfigDict(extra="forbid")


class DocumentRequestUpdate(BaseModel):
    """Schema for updating a document request."""

    position: Annotated[int | None, Field(ge=1)] = None
    name: NameStr | None = None
    description: DescriptionStr = None
    required: bool | None = None

    model_config = ConfigDict(extra="forbid")


class DocumentRequestRead(DocumentRequestBase, FirmScopedSchema, TimestampedSchema):
    """Schema for reading a document request."""

    id: UUID
    task_id: UUID
    status: DocumentStatus
    requested_at: datetime | None = None
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    reviewed_by_user_id: UUID | None = None
    review_comment: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=3)
    ] = None

    model_config = ConfigDict(from_attributes=True)


class DocumentRequestWithFiles(DocumentRequestRead):
    """Document request with uploaded files."""

    uploaded_documents: list["UploadedDocumentRead"] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class DocumentRequestTransition(BaseModel):
    """Schema for transitioning a document request status."""

    status: Literal[
        "requested",
        "submitted",
        "accepted",
        "rejected",
    ]
    comment: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)
    ] = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_comment_for_rejection(self) -> "DocumentRequestTransition":
        """Require comment for rejection transitions."""
        if self.status == "rejected" and not self.comment:
            raise ValueError("Comment is required when rejecting a document")
        return self


# Uploaded Document Schemas
class UploadedDocumentBase(BaseModel):
    """Base schema for uploaded documents."""

    filename: FilenameStr
    content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: Annotated[int, Field(ge=0, le=10485760)]  # 10MB max
    uploaded_via: UploadedVia


class UploadedDocumentCreate(UploadedDocumentBase):
    """Schema for creating an uploaded document record."""

    storage_key: Annotated[str, StringConstraints(min_length=1, max_length=500)]

    model_config = ConfigDict(extra="forbid")


class UploadedDocumentRead(UploadedDocumentBase, FirmScopedSchema, TimestampedSchema):
    """Schema for reading an uploaded document."""

    id: UUID
    request_id: UUID
    uploaded_by_user_id: UUID | None = None

    model_config = ConfigDict(from_attributes=True)


class UploadUrlResponse(BaseModel):
    """Response for a pre-signed upload URL."""

    upload_url: str
    storage_key: str
    headers: dict[str, str] = Field(default_factory=dict)
    expires_at: datetime

    model_config = ConfigDict(extra="forbid")


# Document Request Event Schemas
class DocumentRequestEventRead(FirmScopedSchema, TimestampedSchema):
    """Schema for reading a document request event."""

    id: UUID
    request_id: UUID
    from_status: str
    to_status: str
    actor_type: Literal["user", "client_link", "system"]
    actor_user_id: UUID | None = None
    comment: str | None = None

    model_config = ConfigDict(from_attributes=True)


# Upload Link Schemas
class UploadLinkCreate(BaseModel):
    """Schema for creating an upload link."""

    expires_in_days: Annotated[int, Field(ge=1, le=30)] = 7

    model_config = ConfigDict(extra="forbid")


class UploadLinkRead(FirmScopedSchema, TimestampedSchema):
    """Schema for reading an upload link."""

    id: UUID
    task_id: UUID
    expires_in_days: int
    expires_at: datetime
    created_by_user_id: UUID
    revoked_at: datetime | None = None
    revoked_by_user_id: UUID | None = None
    last_used_at: datetime | None = None
    use_count: Annotated[int, Field(ge=0)]

    model_config = ConfigDict(from_attributes=True)


class UploadLinkWithToken(UploadLinkRead):
    """Upload link response including the plain token (only on creation)."""

    token: str

    model_config = ConfigDict(from_attributes=True)


# Public Upload Schemas
class PublicUploadLinkInfo(BaseModel):
    """Information about a public upload link (no auth required)."""

    task_name: str
    firm_name: str
    expires_at: datetime
    requests: list["PublicDocumentRequestInfo"] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class PublicDocumentRequestInfo(BaseModel):
    """Document request info for public upload page."""

    id: UUID
    position: int
    name: str
    description: str | None = None
    required: bool
    status: DocumentStatus

    model_config = ConfigDict(from_attributes=True)


class PublicUploadRequest(BaseModel):
    """Schema for public file upload."""

    request_id: UUID
    filename: FilenameStr
    content_type: str
    size_bytes: Annotated[int, Field(ge=0, le=10485760)]

    model_config = ConfigDict(extra="forbid")


class PublicUploadUrlResponse(BaseModel):
    """Response for public pre-signed upload URL."""

    upload_url: str
    storage_key: str
    headers: dict[str, str] = Field(default_factory=dict)
    expires_at: datetime

    model_config = ConfigDict(extra="forbid")


# Metrics Schemas (for cross-piece integration)
class MissingCountsResponse(BaseModel):
    """Response for missing document counts per task."""

    task_id: UUID
    missing_count: Annotated[int, Field(ge=0)]
    total_requests: Annotated[int, Field(ge=0)]

    model_config = ConfigDict(from_attributes=True)


class DocumentMetricsResponse(BaseModel):
    """Aggregated document metrics for dashboard."""

    total_requests: Annotated[int, Field(ge=0)]
    by_status: dict[DocumentStatus, Annotated[int, Field(ge=0)]]
    missing_required: Annotated[int, Field(ge=0)]
    pending_review: Annotated[int, Field(ge=0)]
    overdue_tasks_with_missing: Annotated[int, Field(ge=0)]

    model_config = ConfigDict(from_attributes=True)


# Bulk Operations
class BulkDocumentRequestCreate(BaseModel):
    """Schema for creating multiple document requests at once."""

    requests: Annotated[list[DocumentRequestCreate], Field(min_length=1, max_length=50)]

    model_config = ConfigDict(extra="forbid")


class BulkDocumentRequestUpdate(BaseModel):
    """Schema for updating multiple document requests at once."""

    updates: Annotated[
        list[
            Annotated[dict[str, object], Field(description="Must contain 'id' and update fields")]
        ],
        Field(min_length=1, max_length=50),
    ]

    model_config = ConfigDict(extra="forbid")


# Re-export for forward references
ChecklistTemplateRead.model_rebuild()
DocumentRequestWithFiles.model_rebuild()
PublicUploadLinkInfo.model_rebuild()
