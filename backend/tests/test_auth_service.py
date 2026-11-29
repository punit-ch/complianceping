"""Rate-limit rules and firm provisioning at the service level (no HTTP, controllable time)."""

from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.security import verify_password
from app.models import LoginFailure, Role
from app.services.auth import is_rate_limited, normalise_email, record_failure
from app.services.firms import EmailAlreadyRegistered, create_firm_with_admin

SETTINGS = Settings(_env_file=None)
GOOD_PASSWORD = "correct horse battery staple"


def add_failures(db: Session, email: str, ip: str, count: int, minutes_ago: int = 0) -> None:
    when = utcnow() - timedelta(minutes=minutes_ago)
    for _ in range(count):
        record_failure(db, email, ip, when)
    db.flush()


def test_four_failures_are_allowed_five_are_not(db_session: Session) -> None:
    add_failures(db_session, "a@example.test", "1.1.1.1", 4)
    assert not is_rate_limited(db_session, "a@example.test", "1.1.1.1", SETTINGS)
    add_failures(db_session, "a@example.test", "1.1.1.1", 1)
    assert is_rate_limited(db_session, "a@example.test", "1.1.1.1", SETTINGS)


def test_lockout_is_per_account_and_ip_so_an_attacker_cannot_lock_out_the_real_user(
    db_session: Session,
) -> None:
    add_failures(db_session, "victim@example.test", "6.6.6.6", 10)  # attacker's address
    assert is_rate_limited(db_session, "victim@example.test", "6.6.6.6", SETTINGS)
    assert not is_rate_limited(db_session, "victim@example.test", "9.9.9.9", SETTINGS)  # real user


def test_email_matching_is_case_and_whitespace_insensitive(db_session: Session) -> None:
    add_failures(db_session, "Victim@Example.test", "1.1.1.1", 5)
    assert is_rate_limited(db_session, " victim@example.TEST ", "1.1.1.1", SETTINGS)


def test_failures_outside_the_window_are_ignored(db_session: Session) -> None:
    add_failures(db_session, "a@example.test", "1.1.1.1", 10, minutes_ago=16)
    assert not is_rate_limited(db_session, "a@example.test", "1.1.1.1", SETTINGS)


def test_one_ip_sweeping_many_accounts_hits_the_per_ip_cap(db_session: Session) -> None:
    for i in range(30):
        add_failures(db_session, f"user{i}@example.test", "2.2.2.2", 1)
    assert is_rate_limited(db_session, "brand-new@example.test", "2.2.2.2", SETTINGS)
    assert db_session.query(LoginFailure).count() == 30


def test_create_firm_with_admin_makes_an_admin_with_a_hashed_password(db_session: Session) -> None:
    firm, user = create_firm_with_admin(
        db_session,
        firm_name="  Sharma & Co  ",
        admin_email="  Owner@Example.test ",
        admin_name="Meera Sharma",
        password=GOOD_PASSWORD,
    )
    assert firm.name == "Sharma & Co"
    assert firm.timezone == "Asia/Kolkata"
    assert user.role == Role.ADMIN
    assert user.email == normalise_email("Owner@Example.test") == "owner@example.test"
    assert user.password_hash != GOOD_PASSWORD
    assert verify_password(GOOD_PASSWORD, user.password_hash)


@pytest.mark.parametrize("password", ["short", "x" * 11, "x" * 129])
def test_weak_or_oversized_passwords_are_refused(db_session: Session, password: str) -> None:
    with pytest.raises(ValueError, match="Password"):
        create_firm_with_admin(
            db_session,
            firm_name="F",
            admin_email="a@example.test",
            admin_name="A",
            password=password,
        )


def test_duplicate_admin_email_is_refused_case_insensitively(db_session: Session) -> None:
    kwargs = {"firm_name": "F", "admin_name": "A", "password": GOOD_PASSWORD}
    create_firm_with_admin(db_session, admin_email="a@example.test", **kwargs)
    with pytest.raises(EmailAlreadyRegistered):
        create_firm_with_admin(db_session, admin_email="A@EXAMPLE.TEST", **kwargs)


def test_invalid_timezone_and_email_are_refused(db_session: Session) -> None:
    base = {"firm_name": "F", "admin_name": "A", "password": GOOD_PASSWORD}
    with pytest.raises(ValueError, match="timezone"):
        create_firm_with_admin(
            db_session, admin_email="a@example.test", timezone="Mars/Base", **base
        )
    with pytest.raises(ValueError, match="email"):
        create_firm_with_admin(db_session, admin_email="not-an-email", **base)
