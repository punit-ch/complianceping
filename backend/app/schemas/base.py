"""Base Pydantic schemas shared across the application."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class FirmScopedSchema(BaseModel):
    """Schema mixin for firm-scoped entities."""

    firm_id: UUID

    model_config = ConfigDict(from_attributes=True)


class TimestampedSchema(BaseModel):
    """Schema mixin for entities with created/updated timestamps."""

    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
