import re
import uuid
from datetime import date, datetime
from typing import ClassVar, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.models import ClientType

FrequencyName = Literal["monthly", "quarterly", "annual", "one_off"]
_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
_PERIOD_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,31}$")
MIN_DATE, MAX_DATE = date(2000, 1, 1), date(2100, 12, 31)


def _check_date(value: date) -> date:
    if not MIN_DATE <= value <= MAX_DATE:
        raise ValueError("Date must be between 2000 and 2100")
    return value


class Strict(BaseModel):
    # extra="forbid": unknown fields (firm_id, is_demo, ...) are rejected, never silently ignored.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # Optional text fields where "" means "nothing". Stored as NULL so "no value" has one
    # representation (the UI's "no source noted" warning depends on it).
    _blank_means_none: ClassVar[frozenset[str]] = frozenset()

    @field_validator("*", mode="after")
    @classmethod
    def _blank_to_none(cls, value: object, info: ValidationInfo) -> object:
        if value == "" and info.field_name in cls._blank_means_none:
            return None
        return value


# ---- compliance types ---------------------------------------------------------------------


class ComplianceTypeCreate(Strict):
    _blank_means_none: ClassVar[frozenset[str]] = frozenset({"description", "code"})
    name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=32)  # derived from the name when omitted
    description: str | None = Field(default=None, max_length=2000)
    frequency: FrequencyName

    @field_validator("code")
    @classmethod
    def _code(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not _CODE_RE.match(v):
            raise ValueError("Code must be 2-32 characters: lowercase letters, digits, - or _")
        return v


class ComplianceTypeUpdate(Strict):
    _blank_means_none: ClassVar[frozenset[str]] = frozenset({"description"})
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    frequency: FrequencyName | None = None
    is_active: bool | None = None

    @field_validator("name", "frequency", "is_active")
    @classmethod
    def _not_null(cls, v: object) -> object:
        if v is None:
            raise ValueError("This field cannot be cleared")
        return v


class ComplianceTypeBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    frequency: str
    is_active: bool
    is_demo: bool


class ComplianceTypeOut(ComplianceTypeBrief):
    description: str | None
    schedule_count: int = 0
    client_count: int = 0  # active (non-archived) clients this type applies to


# ---- schedules (period + due date) --------------------------------------------------------


class ScheduleCreate(Strict):
    _blank_means_none: ClassVar[frozenset[str]] = frozenset({"source_note"})
    period_key: str = Field(min_length=1, max_length=32)
    label: str = Field(min_length=1, max_length=200)
    period_start: date
    period_end: date
    due_date: date
    source_note: str | None = Field(default=None, max_length=500)

    @field_validator("period_key")
    @classmethod
    def _key(cls, v: str) -> str:
        if not _PERIOD_KEY_RE.match(v):
            raise ValueError("Period key may use letters, digits, space, . _ - (max 32 characters)")
        return v

    @field_validator("period_start", "period_end", "due_date")
    @classmethod
    def _dates(cls, v: date) -> date:
        return _check_date(v)

    @model_validator(mode="after")
    def _order(self) -> Self:
        if self.period_end < self.period_start:
            raise ValueError("Period end cannot be before period start")
        return self


class ScheduleUpdate(Strict):
    _blank_means_none: ClassVar[frozenset[str]] = frozenset({"source_note"})
    """period_key is deliberately not editable: tasks are identified by (client, period)."""

    label: str | None = Field(default=None, min_length=1, max_length=200)
    period_start: date | None = None
    period_end: date | None = None
    due_date: date | None = None
    source_note: str | None = Field(default=None, max_length=500)

    @field_validator("period_start", "period_end", "due_date")
    @classmethod
    def _dates(cls, v: date | None) -> date | None:
        if v is None:
            raise ValueError("This field cannot be cleared")
        return _check_date(v)

    @field_validator("label")
    @classmethod
    def _label(cls, v: str | None) -> str | None:
        if v is None:
            raise ValueError("This field cannot be cleared")
        return v


class ScheduleBulkCreate(Strict):
    schedules: list[ScheduleCreate] = Field(min_length=1, max_length=60)


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    compliance_type_id: uuid.UUID
    period_key: str
    label: str
    period_start: date
    period_end: date
    due_date: date
    source_note: str | None
    is_demo: bool
    updated_at: datetime


# ---- applicability ------------------------------------------------------------------------


class ClientTypesReplace(Strict):
    type_ids: list[uuid.UUID] = Field(max_length=100)


class ApplyRequest(Strict):
    """Exactly one selector: every active client, or every active client of the listed types."""

    all_active: bool = False
    client_types: list[ClientType] | None = Field(default=None, max_length=8)

    @model_validator(mode="after")
    def _one_selector(self) -> Self:
        chosen = int(self.all_active) + int(bool(self.client_types))
        if chosen != 1:
            raise ValueError("Choose exactly one of: all_active, or client_types")
        return self


class ApplyResult(BaseModel):
    matched_clients: int
    added: int
    already_applied: int
