"""Task status rules (pure) and the database guarantees on compliance_tasks."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import ComplianceSchedule, ComplianceTask, ComplianceType, Firm
from app.services.tasks import derive_status, firm_today
from tests.factories import make_client, make_firm, make_user

TODAY = date(2026, 11, 10)
DONE = datetime(2026, 11, 1, tzinfo=UTC)


# ---- derive_status: the boundaries that matter --------------------------------------------


@pytest.mark.parametrize(
    ("due", "window", "expected"),
    [
        (date(2026, 11, 9), 7, "overdue"),  # yesterday
        (date(2026, 11, 10), 7, "due_soon"),  # due TODAY is not overdue yet
        (date(2026, 11, 11), 7, "due_soon"),
        (date(2026, 11, 17), 7, "due_soon"),  # exactly today + window: still due soon
        (date(2026, 11, 18), 7, "upcoming"),  # one day beyond the window
        (date(2026, 11, 11), 1, "due_soon"),
        (date(2026, 11, 12), 1, "upcoming"),
        (date(2026, 12, 8), 28, "due_soon"),
        (date(2026, 12, 9), 28, "upcoming"),
        (date(2020, 1, 1), 7, "overdue"),
        (date(2030, 1, 1), 7, "upcoming"),
    ],
)
def test_status_boundaries(due: date, window: int, expected: str) -> None:
    assert derive_status(None, due, TODAY, window) == expected


def test_a_completed_task_is_completed_whatever_its_date() -> None:
    for due in (date(2020, 1, 1), TODAY, date(2030, 1, 1)):
        assert derive_status(DONE, due, TODAY, 7) == "completed"


# ---- firm_today: the firm's calendar, not the server's ------------------------------------


def _firm(tz: str) -> Firm:
    return Firm(name="x", timezone=tz)


def test_just_after_midnight_in_india_it_is_already_the_next_day() -> None:
    instant = datetime(2026, 10, 30, 19, 0, tzinfo=UTC)  # 00:30 on 31 Oct in Kolkata
    assert firm_today(_firm("Asia/Kolkata"), instant) == date(2026, 10, 31)
    assert firm_today(_firm("UTC"), instant) == date(2026, 10, 30)


def test_just_before_midnight_in_india_it_is_still_the_same_day() -> None:
    instant = datetime(2026, 10, 30, 18, 29, tzinfo=UTC)  # 23:59 on 30 Oct in Kolkata
    assert firm_today(_firm("Asia/Kolkata"), instant) == date(2026, 10, 30)


def test_a_timezone_behind_utc_lags_the_server() -> None:
    instant = datetime(2026, 10, 30, 3, 0, tzinfo=UTC)
    assert firm_today(_firm("America/Los_Angeles"), instant) == date(2026, 10, 29)


def test_daylight_saving_changes_do_not_shift_the_date_wrongly() -> None:
    # 2026-03-08 07:30 UTC is 23:30 on 7 March in New York (EST) and 03:30 on 8 March in EDT terms
    assert firm_today(_firm("America/New_York"), datetime(2026, 3, 8, 4, 59, tzinfo=UTC)) == date(
        2026, 3, 7
    )
    assert firm_today(_firm("America/New_York"), datetime(2026, 3, 8, 5, 0, tzinfo=UTC)) == date(
        2026, 3, 8
    )


# ---- database guarantees ------------------------------------------------------------------


@pytest.fixture
def two(db_session: Session):  # type: ignore[no-untyped-def]
    """Two firms, each with a user, a client, a type and a period."""
    out = {}
    for label in ("a", "b"):
        firm = make_firm(db_session, f"Firm {label}")
        user = make_user(db_session, firm, f"{label}@example.test")
        client = make_client(db_session, firm, f"Client {label}")
        ctype = ComplianceType(
            firm_id=firm.id, code=f"type-{label}", name=label, frequency="annual"
        )
        db_session.add(ctype)
        db_session.flush()
        sched = ComplianceSchedule(
            firm_id=firm.id,
            compliance_type_id=ctype.id,
            period_key="2026",
            label="Y",
            period_start=date(2026, 1, 1),
            period_end=date(2026, 12, 31),
            due_date=date(2027, 1, 31),
        )
        db_session.add(sched)
        db_session.flush()
        out[label] = {"firm": firm, "user": user, "client": client, "sched": sched}
    return out


def _task(db: Session, who: dict, **extra: object) -> ComplianceTask:  # type: ignore[type-arg]
    task = ComplianceTask(
        firm_id=who["firm"].id, client_id=who["client"].id, schedule_id=who["sched"].id, **extra
    )
    db.add(task)
    db.flush()
    return task


def test_a_task_is_created_open_with_no_override(db_session: Session, two) -> None:  # type: ignore[no-untyped-def]
    task = _task(db_session, two["a"])
    db_session.refresh(task)
    assert task.completed_at is None and task.due_date_override is None and task.id is not None


def test_database_refuses_a_second_task_for_the_same_client_and_period(
    db_session: Session, two
) -> None:  # type: ignore[no-untyped-def]
    _task(db_session, two["a"])
    with pytest.raises(IntegrityError), db_session.begin_nested():
        _task(db_session, two["a"])


def test_database_refuses_cross_firm_links(db_session: Session, two) -> None:  # type: ignore[no-untyped-def]
    a, b = two["a"], two["b"]
    with pytest.raises(IntegrityError), db_session.begin_nested():  # A's client with B's period
        db_session.add(
            ComplianceTask(
                firm_id=a["firm"].id, client_id=a["client"].id, schedule_id=b["sched"].id
            )
        )
        db_session.flush()
    with pytest.raises(IntegrityError), db_session.begin_nested():  # B's client with A's period
        db_session.add(
            ComplianceTask(
                firm_id=a["firm"].id, client_id=b["client"].id, schedule_id=a["sched"].id
            )
        )
        db_session.flush()
    with (
        pytest.raises(IntegrityError),
        db_session.begin_nested(),
    ):  # completed by a user of another firm
        _task(db_session, a, completed_at=DONE, completed_by_user_id=b["user"].id)


@pytest.mark.parametrize(
    "bad",
    [
        {"due_date_override": date(2026, 12, 1)},  # override without a reason or actor
        {"override_reason": "because"},  # reason without an override
        {"due_date_override": date(2026, 12, 1), "override_reason": "ok reason"},  # missing actor
        {
            "due_date_override": date(2026, 12, 1),
            "override_reason": "  ",
            "overridden_by_user_id": "USER",
        },
        {
            "due_date_override": date(2026, 12, 1),
            "override_reason": "ab",
            "overridden_by_user_id": "USER",
        },
        {
            "due_date_override": date(1999, 1, 1),
            "override_reason": "valid text",
            "overridden_by_user_id": "USER",
        },
        {
            "due_date_override": date(2101, 1, 1),
            "override_reason": "valid text",
            "overridden_by_user_id": "USER",
        },
        {"completed_at": DONE},  # completion without who
        {"completed_by_user_id": "USER"},  # who without completion
    ],
)
def test_database_checks_keep_overrides_and_completions_consistent(
    db_session: Session,
    two,
    bad: dict[str, object],  # type: ignore[no-untyped-def]
) -> None:
    fields = {k: (two["a"]["user"].id if v == "USER" else v) for k, v in bad.items()}
    with pytest.raises(IntegrityError), db_session.begin_nested():
        _task(db_session, two["a"], **fields)


def test_a_complete_and_valid_override_is_accepted(db_session: Session, two) -> None:  # type: ignore[no-untyped-def]
    task = _task(
        db_session,
        two["a"],
        due_date_override=date(2027, 2, 15),
        override_reason="Client abroad",
        overridden_by_user_id=two["a"]["user"].id,
        completed_at=DONE,
        completed_by_user_id=two["a"]["user"].id,
    )
    assert task.override_reason == "Client abroad"


def test_a_period_with_tasks_cannot_be_deleted_at_the_database_level(
    db_session: Session, two
) -> None:  # type: ignore[no-untyped-def]
    _task(db_session, two["a"])
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.delete(two["a"]["sched"])
        db_session.flush()
