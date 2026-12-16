"""Pydantic schemas for the reminders feature."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.base import FirmScopedSchema, TimestampedSchema

# Type aliases
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
NameStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
DescriptionStr = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=5000)]


class ReminderStatus(StrEnum):
    """Status of a reminder."""

    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ReminderRuleBase(BaseModel):
    """Base schema for reminder rules."""

    compliance_type_id: UUID
    name: NameStr
    description: DescriptionStr = None
    days_before_due: Annotated[int, Field(ge=0)] = 0
    is_active: bool = True
    email_template_id: UUID | None = None


class ReminderRuleCreate(ReminderRuleBase):
    """Schema for creating a reminder rule."""

    model_config = ConfigDict(extra="forbid")


class ReminderRuleUpdate(BaseModel):
    """Schema for updating a reminder rule."""

    name: NameStr | None = None
    description: DescriptionStr = None
    days_before_due: Annotated[int | None, Field(ge=0)] = None
    is_active: bool | None = None
    email_template_id: UUID | None = None

    model_config = ConfigDict(extra="forbid")


class ReminderRuleRead(ReminderRuleBase, FirmScopedSchema, TimestampedSchema):
    """Schema for reading a reminder rule."""

    id: UUID

    model_config = ConfigDict(from_attributes=True)


# Reminder schemas
class ReminderBase(BaseModel):
    """Base schema for reminders."""

    task_id: UUID
    rule_id: UUID
    scheduled_for: datetime
    max_attempts: Annotated[int, Field(ge=1)] = 3


class ReminderCreate(ReminderBase):
    """Schema for creating a reminder (internal use)."""

    dedupe_key: str

    model_config = ConfigDict(extra="forbid")


class ReminderRead(ReminderBase, FirmScopedSchema, TimestampedSchema):
    """Schema for reading a reminder."""

    id: UUID
    dedupe_key: str
    status: ReminderStatus
    attempts: Annotated[int, Field(ge=0)]
    next_attempt_at: datetime | None = None
    last_error: Annotated[str | None, StringConstraints(strip_whitespace=True)] = None
    sent_at: datetime | None = None
    last_sent_by_user_id: UUID | None = None
    cancelled_at: datetime | None = None
    cancelled_by_user_id: UUID | None = None

    model_config = ConfigDict(from_attributes=True)


class ReminderListItem(ReminderRead):
    """Lightweight reminder for list views."""

    task_name: str | None = None
    client_name: str | None = None
    rule_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ReminderRetry(BaseModel):
    """Schema for retrying a failed reminder."""

    model_config = ConfigDict(extra="forbid")


class ReminderCancel(BaseModel):
    """Schema for cancelling a reminder."""

    reason: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=500)] = None

    model_config = ConfigDict(extra="forbid")


class RemindersGenerateRequest(BaseModel):
    """Request to generate reminders for a schedule period."""

    schedule_id: UUID

    model_config = ConfigDict(extra="forbid")


class RemindersGenerateResponse(BaseModel):
    """Response for reminder generation."""

    created: int
    skipped: int

    model_config = ConfigDict(from_attributes=True)


class ReminderClaimResult(BaseModel):
    """Result of claiming reminders for processing."""

    reminder_id: UUID
    task_id: UUID
    rule_id: UUID
    scheduled_for: datetime
    email_template_id: UUID | None = None

    model_config = ConfigDict(from_attributes=True)


# Email provider schemas
class EmailProviderType(StrEnum):
    """Email provider type."""

    CONSOLE = "console"  # Prints to stdout
    SMTP = "smtp"
    RESEND = "resend"
    SENDGRID = "sendgrid"
    TEST = "test"  # Redirects to test address


class EmailMessage(BaseModel):
    """Email message to send."""

    to: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    html_body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    text_body: Annotated[str | None, StringConstraints(strip_whitespace=True)] = None


class EmailSendResult(BaseModel):
    """Result of sending an email."""

    success: bool
    message_id: str | None = None
    error: str | None = None
    is_permanent_failure: bool = False


__all__ = [
    "ReminderStatus",
    "ReminderRuleBase",
    "ReminderRuleCreate",
    "ReminderRuleUpdate",
    "ReminderRuleRead",
    "ReminderBase",
    "ReminderCreate",
    "ReminderRead",
    "ReminderListItem",
    "ReminderRetry",
    "ReminderCancel",
    "RemindersGenerateRequest",
    "RemindersGenerateResponse",
    "ReminderClaimResult",
    "EmailProviderType",
    "EmailMessage",
    "EmailSendResult",
]
