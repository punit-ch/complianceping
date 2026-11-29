"""Authentication use cases: login, rate limiting, session lifecycle.

Services never raise HTTP errors; the API layer translates these exceptions.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.security import (
    generate_token,
    hash_password,
    hash_token,
    password_needs_rehash,
    verify_password,
)
from app.models import AuthSession, Firm, LoginFailure, User

# Only write last_seen_at when it is at least this stale, to avoid a DB write on every request.
LAST_SEEN_TOUCH_INTERVAL = timedelta(minutes=1)


class InvalidCredentials(Exception):
    """Deliberately vague: never say whether the email or the password was wrong."""


class RateLimited(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("too many failed login attempts")
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class ResolvedSession:
    session: AuthSession
    user: User
    firm: Firm


@lru_cache
def _dummy_hash() -> str:
    # Verified against when the email is unknown, so "no such user" costs about the same time
    # as "wrong password" and response timing does not reveal which emails exist.
    return hash_password("dummy-password-for-timing-equalisation")


def normalise_email(email: str) -> str:
    return email.strip().lower()


def _identifier_hash(email: str) -> str:
    return hash_token(normalise_email(email))


def is_rate_limited(
    db: Session, email: str, ip: str, settings: Settings, now: datetime | None = None
) -> bool:
    """Block after repeated failures. The main key is (account, IP), so an attacker hammering one
    account cannot lock the real user out from a different IP. A larger per-IP cap stops one
    machine from sweeping many accounts."""
    now = now or utcnow()
    since = now - timedelta(minutes=settings.login_window_minutes)
    per_pair = db.scalar(
        select(func.count())
        .select_from(LoginFailure)
        .where(
            LoginFailure.identifier_hash == _identifier_hash(email),
            LoginFailure.ip_address == ip,
            LoginFailure.attempted_at >= since,
        )
    )
    per_ip = db.scalar(
        select(func.count())
        .select_from(LoginFailure)
        .where(LoginFailure.ip_address == ip, LoginFailure.attempted_at >= since)
    )
    return (per_pair or 0) >= settings.login_max_failures_per_account_ip or (
        per_ip or 0
    ) >= settings.login_max_failures_per_ip


def record_failure(db: Session, email: str, ip: str, now: datetime | None = None) -> None:
    db.add(
        LoginFailure(
            identifier_hash=_identifier_hash(email), ip_address=ip, attempted_at=now or utcnow()
        )
    )


def authenticate(
    db: Session,
    email: str,
    password: str,
    ip: str,
    settings: Settings,
    now: datetime | None = None,
) -> User:
    """Return the user for valid credentials. Failures are recorded (caller must commit)."""
    now = now or utcnow()
    if is_rate_limited(db, email, ip, settings, now):
        raise RateLimited(settings.login_window_minutes * 60)

    user = db.scalar(select(User).where(func.lower(User.email) == normalise_email(email)))
    # Always run exactly one password verification, whether or not the user exists.
    hash_to_check = user.password_hash if user else _dummy_hash()
    password_ok = verify_password(password, hash_to_check)

    firm = db.get(Firm, user.firm_id) if user else None
    if not (user and password_ok and user.is_active and firm and firm.is_active):
        record_failure(db, email, ip, now)
        raise InvalidCredentials

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = now
    return user


def create_session(
    db: Session, user: User, settings: Settings, now: datetime | None = None
) -> tuple[AuthSession, str]:
    """Create a session; returns (row, raw token). The raw token exists only in the return value."""
    now = now or utcnow()
    token = generate_token()
    row = AuthSession(
        firm_id=user.firm_id,
        user_id=user.id,
        token_hash=hash_token(token),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(days=settings.session_absolute_timeout_days),
    )
    db.add(row)
    db.flush()
    return row, token


def resolve_session(
    db: Session, raw_token: str, settings: Settings, now: datetime | None = None
) -> ResolvedSession | None:
    """Return the live session for a cookie token, or None if unknown, revoked, expired,
    idle too long, or belonging to a disabled user or firm."""
    now = now or utcnow()
    row = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(raw_token)))
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        return None
    if now - row.last_seen_at > timedelta(minutes=settings.session_idle_timeout_minutes):
        return None
    user = db.get(User, row.user_id)
    firm = db.get(Firm, row.firm_id)
    if user is None or firm is None or not user.is_active or not firm.is_active:
        return None
    if now - row.last_seen_at >= LAST_SEEN_TOUCH_INTERVAL:
        row.last_seen_at = now
    return ResolvedSession(session=row, user=user, firm=firm)


def revoke_session(row: AuthSession, now: datetime | None = None) -> None:
    row.revoked_at = now or utcnow()
