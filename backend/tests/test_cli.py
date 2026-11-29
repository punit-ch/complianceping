import contextlib
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import cli
from app.models import Role, User

ARGS = [
    "create-firm",
    "--name",
    "CLI Firm",
    "--admin-email",
    "cli@example.test",
    "--admin-name",
    "C",
]


def use_session(monkeypatch: pytest.MonkeyPatch, db: Session) -> None:
    """Make the CLI use the test transaction instead of opening its own committed session."""
    monkeypatch.setattr(cli, "get_session_factory", lambda: lambda: contextlib.nullcontext(db))


def test_create_firm_command_succeeds(
    monkeypatch: pytest.MonkeyPatch, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    use_session(monkeypatch, db_session)
    monkeypatch.setenv("COMPLIANCEPING_ADMIN_PASSWORD", "a-long-enough-password")
    assert cli.main(ARGS) == 0
    assert "Created firm 'CLI Firm'" in capsys.readouterr().out
    assert db_session.query(User).filter_by(email="cli@example.test", role=Role.ADMIN).count() == 1


def test_create_firm_command_reports_duplicates_and_weak_passwords(
    monkeypatch: pytest.MonkeyPatch, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    use_session(monkeypatch, db_session)
    monkeypatch.setenv("COMPLIANCEPING_ADMIN_PASSWORD", "a-long-enough-password")
    assert cli.main(ARGS) == 0
    assert cli.main(ARGS) == 1
    assert "already registered" in capsys.readouterr().err
    monkeypatch.setenv("COMPLIANCEPING_ADMIN_PASSWORD", "short")
    assert cli.main([*ARGS[:4], "other@example.test", *ARGS[5:]]) == 2
    assert "at least 12" in capsys.readouterr().err


def test_unreachable_database_gives_a_friendly_message_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken_factory() -> Callable[[], Any]:
        raise OperationalError("connect", {}, Exception("refused"))

    monkeypatch.setattr(cli, "get_session_factory", broken_factory)
    monkeypatch.setenv("COMPLIANCEPING_ADMIN_PASSWORD", "a-long-enough-password")
    assert cli.main(ARGS) == 3
    err = capsys.readouterr().err
    assert "Could not connect to the database" in err
    assert "Traceback" not in err
