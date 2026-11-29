import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import ClientType

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[0-9+\-() ]{5,20}$")


def _clean_email(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    email = value.strip().lower()
    # Pragmatic shape check only; real validation is whether a message arrives.
    if len(email) > 320 or not _EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address")
    return email


def _clean_phone(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    phone = value.strip()
    if not _PHONE_RE.match(phone):
        raise ValueError("Phone may contain digits, spaces and + - ( ) only (5 to 20 characters)")
    return phone


class ClientBase(BaseModel):
    # extra="forbid": a client-supplied firm_id (or any unknown field) is rejected, never ignored.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("email", check_fields=False)
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        return _clean_email(v)

    @field_validator("phone", check_fields=False)
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return _clean_phone(v)


class ClientCreate(ClientBase):
    name: str = Field(min_length=1, max_length=200)
    client_type: ClientType
    email: str | None = None
    phone: str | None = None
    notes: str | None = Field(default=None, max_length=5000)
    assigned_user_id: uuid.UUID | None = None


class ClientUpdate(ClientBase):
    """PATCH body: only fields that are present are changed; `null` clears optional fields."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    client_type: ClientType | None = None
    email: str | None = None
    phone: str | None = None
    notes: str | None = Field(default=None, max_length=5000)
    assigned_user_id: uuid.UUID | None = None

    @field_validator("name", "client_type")
    @classmethod
    def _not_null_when_present(cls, v: object) -> object:
        if v is None:
            raise ValueError("This field cannot be cleared")
        return v


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    client_type: str
    email: str | None
    phone: str | None
    notes: str | None
    assigned_user_id: uuid.UUID | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The browser reads the chosen file and sends its text, so no multipart dependency is needed
    # and the request is JSON (which cross-site forms cannot send).
    csv_text: str = Field(min_length=1, max_length=2_500_000)
    dry_run: bool = True  # safe by default: you must ask for a real import explicitly


class ImportIssueOut(BaseModel):
    row: int
    kind: Literal["error", "duplicate"]
    column: str | None
    message: str


class ImportResult(BaseModel):
    dry_run: bool
    committed: bool
    total_rows: int
    importable_rows: int
    duplicate_rows: int
    error_rows: int
    imported: int
    issues: list[ImportIssueOut]
    issues_truncated: bool
    warnings: list[str]
