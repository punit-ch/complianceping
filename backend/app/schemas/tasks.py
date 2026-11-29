import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.compliance import Strict, _check_date

TaskStatus = Literal["upcoming", "due_soon", "overdue", "completed"]
StatusFilter = Literal["open", "overdue", "due_soon", "upcoming", "completed", "all"]


class TaskOut(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    client_name: str
    compliance_type_id: uuid.UUID
    type_code: str
    type_name: str
    schedule_id: uuid.UUID
    period_key: str
    period_label: str
    scheduled_due_date: date
    due_date_override: date | None
    override_reason: str | None
    effective_due_date: date
    status: TaskStatus
    days_until_due: int  # negative when overdue
    completed_at: datetime | None
    is_demo: bool


class TaskSummary(BaseModel):
    overdue: int
    due_soon: int
    upcoming: int
    completed: int
    today: (
        date  # "today" in the firm's timezone, so the UI can show what the numbers are relative to
    )
    due_soon_days: int


class GenerateResult(BaseModel):
    eligible_clients: int
    created: int
    already_existed: int


class OverrideRequest(Strict):
    due_date: date
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("due_date")
    @classmethod
    def _range(cls, v: date) -> date:
        return _check_date(v)


class PurgeResult(BaseModel):
    types: int
    schedules: int
    tasks: int
    applicability_rows: int


class FirmSettingsOut(BaseModel):
    name: str
    timezone: str
    due_soon_days: int


class FirmSettingsUpdate(Strict):
    due_soon_days: int | None = Field(default=None, ge=1, le=90)
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("due_soon_days", "timezone")
    @classmethod
    def _not_null(cls, v: object) -> object:
        if v is None:
            raise ValueError("This field cannot be cleared")
        return v
