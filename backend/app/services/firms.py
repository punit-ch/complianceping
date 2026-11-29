"""Firm provisioning. There is deliberately no public sign-up: firms are created by an operator."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password, validate_new_password
from app.models import Firm, Role, User
from app.services.auth import normalise_email


class EmailAlreadyRegistered(Exception):
    pass


def create_firm_with_admin(
    db: Session,
    *,
    firm_name: str,
    admin_email: str,
    admin_name: str,
    password: str,
    timezone: str = "Asia/Kolkata",
) -> tuple[Firm, User]:
    """Create a firm and its first admin. Caller commits. Raises ValueError on bad input."""
    validate_new_password(password)
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown timezone: {timezone!r}") from exc
    email = normalise_email(admin_email)
    if "@" not in email or len(email) > 320:
        raise ValueError("Invalid email address")
    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise EmailAlreadyRegistered(email)

    firm = Firm(name=firm_name.strip(), timezone=timezone)
    db.add(firm)
    db.flush()
    user = User(
        firm_id=firm.id,
        email=email,
        full_name=admin_name.strip(),
        password_hash=hash_password(password),
        role=Role.ADMIN,
    )
    db.add(user)
    db.flush()
    return firm, user


def update_firm_settings(db: Session, firm: Firm, actor: User, changes: dict[str, object]) -> Firm:
    """Admin-editable firm settings. Caller commits. Raises ValueError on bad input."""
    from app.services.audit import record_audit

    diff: dict[str, dict[str, object]] = {}
    if "timezone" in changes:
        tz = str(changes["timezone"])
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"Unknown timezone: {tz!r}") from None
    for field, value in changes.items():
        old = getattr(firm, field)
        if old != value:
            diff[field] = {"from": old, "to": value}
            setattr(firm, field, value)
    if diff:
        db.flush()
        record_audit(
            db,
            firm_id=firm.id,
            actor_user_id=actor.id,
            action="firm.settings_updated",
            entity_type="firm",
            entity_id=firm.id,
            details={"changes": diff},
        )
    return firm
