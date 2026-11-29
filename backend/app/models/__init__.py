"""Import every model here so Alembic's autogenerate sees them on Base.metadata."""

from app.models.audit import AuditLog
from app.models.auth import AuthSession, LoginFailure
from app.models.client import Client, ClientType
from app.models.compliance import (
    ClientComplianceType,
    ComplianceSchedule,
    ComplianceType,
    Frequency,
)
from app.models.firm import Firm
from app.models.task import ComplianceTask
from app.models.user import Role, User

__all__ = [
    "AuditLog",
    "AuthSession",
    "Client",
    "ClientComplianceType",
    "ClientType",
    "ComplianceSchedule",
    "ComplianceTask",
    "ComplianceType",
    "Firm",
    "Frequency",
    "LoginFailure",
    "Role",
    "User",
]
