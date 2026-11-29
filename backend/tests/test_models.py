"""Database invariants: these must hold even if application code has a bug."""

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Firm, Role, User
from tests.factories import FAKE_HASH, make_firm, make_user


def test_firm_defaults_are_applied_by_the_database(db_session: Session) -> None:
    firm = make_firm(db_session)
    db_session.refresh(firm)
    assert firm.id is not None
    assert firm.timezone == "Asia/Kolkata"
    assert firm.is_active is True
    assert firm.created_at.tzinfo is not None  # timestamps are timezone-aware (UTC)


def test_blank_firm_name_is_rejected(db_session: Session) -> None:
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(Firm(name="   "))
        db_session.flush()


def test_user_defaults_to_staff_role(db_session: Session) -> None:
    firm = make_firm(db_session)
    user = User(firm_id=firm.id, email="a@example.test", full_name="A", password_hash=FAKE_HASH)
    db_session.add(user)
    db_session.flush()
    db_session.refresh(user)
    assert user.role == Role.STAFF


def test_invalid_role_is_rejected_by_check_constraint(db_session: Session) -> None:
    firm = make_firm(db_session)
    with pytest.raises(IntegrityError), db_session.begin_nested():
        make_user(db_session, firm, role="superuser")


def test_email_is_unique_case_insensitively_even_across_firms(db_session: Session) -> None:
    firm_a = make_firm(db_session, "Firm A")
    firm_b = make_firm(db_session, "Firm B")
    make_user(db_session, firm_a, email="Priya@Example.test")
    with pytest.raises(IntegrityError), db_session.begin_nested():
        make_user(db_session, firm_b, email="priya@example.test")


def test_user_must_belong_to_an_existing_firm(db_session: Session) -> None:
    import uuid

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            User(
                firm_id=uuid.uuid4(), email="x@example.test", full_name="X", password_hash=FAKE_HASH
            )
        )
        db_session.flush()


def test_firm_with_users_cannot_be_deleted(db_session: Session) -> None:
    firm = make_firm(db_session)
    make_user(db_session, firm)
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(delete(Firm).where(Firm.id == firm.id))


def test_audit_log_rejects_an_actor_from_another_firm(db_session: Session) -> None:
    from app.models import AuditLog

    firm_a, firm_b = make_firm(db_session, "A"), make_firm(db_session, "B")
    user_b = make_user(db_session, firm_b)
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(AuditLog(firm_id=firm_a.id, actor_user_id=user_b.id, action="x.y"))
        db_session.flush()


def test_audit_log_rejects_unknown_actor_type_and_blank_action(db_session: Session) -> None:
    from app.models import AuditLog

    firm = make_firm(db_session)
    for bad in ({"actor_type": "robot", "action": "a.b"}, {"action": "  "}):
        with pytest.raises(IntegrityError), db_session.begin_nested():
            db_session.add(AuditLog(firm_id=firm.id, **bad))
            db_session.flush()


@pytest.mark.parametrize("bad", [0, -1, 91, 1000])
def test_database_enforces_the_due_soon_window_range(db_session: Session, bad: int) -> None:
    """Regression: Alembic does not autogenerate CHECKs on existing tables, so the migration
    needs it by hand. If it is missing, this fails."""
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(Firm(name="Bad window", due_soon_days=bad))
        db_session.flush()


def test_due_soon_window_defaults_to_seven_days_and_accepts_the_bounds(db_session: Session) -> None:
    default = make_firm(db_session, "Default window")
    db_session.refresh(default)
    assert default.due_soon_days == 7
    for ok in (1, 90):
        db_session.add(Firm(name=f"Window {ok}", due_soon_days=ok))
    db_session.flush()
