"""User management use cases (admin-only except changing your own password).

Services flush but never commit; the route commits. Security-relevant rules live here:
 * you cannot lock the firm out by removing or deactivating its last active admin,
 * deactivating a user revokes their sessions (reactivation must not resurrect them),
 * every change is written to the audit log in the same transaction.
"""

import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.security import hash_password, validate_new_password, verify_password
from app.models import AuthSession, Role, User
from app.schemas.user import UserCreate, UserUpdate
from app.services.audit import record_audit
from app.services.auth import RateLimited, is_rate_limited, normalise_email, record_failure


class UserNotFound(Exception):
    pass


class EmailTaken(Exception):
    pass


class RuleViolation(Exception):
    """A request that is well-formed but not allowed (maps to HTTP 409)."""


class WrongCurrentPassword(Exception):
    pass


def get_or_404(db: Session, firm_id: uuid.UUID, user_id: uuid.UUID) -> User:
    user = db.scalar(select(User).where(User.firm_id == firm_id, User.id == user_id))
    if user is None:  # same answer for "missing" and "belongs to another firm"
        raise UserNotFound
    return user


def list_users(db: Session, firm_id: uuid.UUID) -> list[User]:
    return list(
        db.scalars(select(User).where(User.firm_id == firm_id).order_by(User.full_name, User.id))
    )


def revoke_user_sessions(
    db: Session, user_id: uuid.UUID, now: datetime | None = None, keep: uuid.UUID | None = None
) -> None:
    stmt = (
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now or utcnow())
    )
    if keep is not None:
        stmt = stmt.where(AuthSession.id != keep)
    db.execute(stmt)


def create_user(db: Session, firm_id: uuid.UUID, actor: User, data: UserCreate) -> User:
    validate_new_password(data.password)  # ValueError -> 422 in the route
    email = normalise_email(data.email)
    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise EmailTaken
    user = User(
        firm_id=firm_id,
        email=email,
        full_name=data.full_name,
        password_hash=hash_password(data.password),
        role=data.role,
    )
    try:
        with db.begin_nested():
            db.add(user)
            db.flush()
    except IntegrityError:
        raise EmailTaken from None
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="user.created",
        entity_type="user",
        entity_id=user.id,
        details={"email": email, "role": data.role},
    )
    return user


def _other_active_admins(db: Session, firm_id: uuid.UUID, excluding: uuid.UUID) -> int:
    # FOR UPDATE serialises concurrent admin changes in the same firm, so two admins cannot each
    # demote the other at the same moment and leave the firm with nobody in charge.
    rows = db.scalars(
        select(User.id)
        .where(
            User.firm_id == firm_id,
            User.role == Role.ADMIN,
            User.is_active.is_(True),
            User.id != excluding,
        )
        .with_for_update()
    ).all()
    return len(rows)


def update_user(
    db: Session, firm_id: uuid.UUID, actor: User, user_id: uuid.UUID, data: UserUpdate
) -> User:
    target = get_or_404(db, firm_id, user_id)
    changes = data.model_dump(exclude_unset=True)
    new_active = changes.get("is_active", target.is_active)
    new_role = changes.get("role", target.role)

    if target.id == actor.id and new_active is False:
        raise RuleViolation("You cannot deactivate your own account")
    losing_admin = (
        target.is_active
        and target.role == Role.ADMIN
        and (new_active is False or new_role != Role.ADMIN)
    )
    if losing_admin and _other_active_admins(db, firm_id, target.id) == 0:
        raise RuleViolation("The firm must keep at least one active administrator")

    diff: dict[str, dict[str, object]] = {}
    for field, value in changes.items():
        old = getattr(target, field)
        if old != value:
            diff[field] = {"from": old, "to": value}
            setattr(target, field, value)
    if not diff:
        return target

    if diff.get("is_active", {}).get("to") is False:
        # Reactivating later must not bring old sessions back to life.
        revoke_user_sessions(db, target.id)
    db.flush()
    action = "user.updated"
    if "is_active" in diff:
        action = "user.reactivated" if new_active else "user.deactivated"
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action=action,
        entity_type="user",
        entity_id=target.id,
        details={"changes": diff},
    )
    return target


def reset_password(
    db: Session, firm_id: uuid.UUID, actor: User, user_id: uuid.UUID, new_password: str
) -> None:
    target = get_or_404(db, firm_id, user_id)
    if target.id == actor.id:
        raise RuleViolation("Use “change password” for your own account")
    validate_new_password(new_password)
    target.password_hash = hash_password(new_password)
    revoke_user_sessions(db, target.id)
    db.flush()
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="user.password_reset",
        entity_type="user",
        entity_id=target.id,
    )


def change_own_password(
    db: Session,
    user: User,
    current_session_id: uuid.UUID,
    current_password: str,
    new_password: str,
    ip: str,
    settings: Settings,
) -> None:
    """A stolen session alone must not be enough to take over the account, so the current
    password is required and wrong guesses feed the same rate limiter as login."""
    if is_rate_limited(db, user.email, ip, settings):
        raise RateLimited(settings.login_window_minutes * 60)
    if not verify_password(current_password, user.password_hash):
        record_failure(db, user.email, ip)
        raise WrongCurrentPassword
    validate_new_password(new_password)
    if verify_password(new_password, user.password_hash):
        raise ValueError("New password must be different from the current one")
    user.password_hash = hash_password(new_password)
    # Log out every other device; keep the one making the change.
    revoke_user_sessions(db, user.id, keep=current_session_id)
    db.flush()
    record_audit(
        db,
        firm_id=user.firm_id,
        actor_user_id=user.id,
        action="user.password_changed",
        entity_type="user",
        entity_id=user.id,
    )
