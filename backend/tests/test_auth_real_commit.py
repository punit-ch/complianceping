"""Runs the real get_db() (no override) against the test database, so commit/rollback behaviour
is the real thing. Data is committed for real, so the fixture wipes the tables afterwards."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from app.db.session import get_session_factory
from app.main import app
from app.models import AuthSession, LoginFailure
from app.services.firms import create_firm_with_admin

PASSWORD = "correct horse battery staple"


@pytest.fixture
def committed_admin(engine: Engine) -> Iterator[None]:
    with get_session_factory()() as db:
        create_firm_with_admin(
            db,
            firm_name="Committed Firm",
            admin_email="real@example.test",
            admin_name="Real Admin",
            password=PASSWORD,
        )
        db.commit()
    yield
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE login_failures, sessions, users, firms CASCADE"))


def test_failed_login_is_recorded_even_though_the_request_returns_an_error(
    committed_admin: None,
) -> None:
    response = TestClient(app).post(
        "/api/auth/login", json={"email": "real@example.test", "password": "wrong password"}
    )
    assert response.status_code == 401
    with get_session_factory()() as db:  # a brand new session: only committed rows are visible
        assert len(db.scalars(select(LoginFailure)).all()) == 1


def test_successful_login_and_logout_are_durable(committed_admin: None) -> None:
    client = TestClient(app)
    login = client.post(
        "/api/auth/login", json={"email": "real@example.test", "password": PASSWORD}
    )
    assert login.status_code == 200
    with get_session_factory()() as db:
        assert len(db.scalars(select(AuthSession)).all()) == 1

    csrf = login.json()["csrf_token"]
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    with get_session_factory()() as db:
        assert db.scalars(select(AuthSession)).one().revoked_at is not None


def test_rate_limit_persists_across_requests_with_real_commits(committed_admin: None) -> None:
    client = TestClient(app)
    for _ in range(5):
        client.post("/api/auth/login", json={"email": "real@example.test", "password": "nope"})
    blocked = client.post(
        "/api/auth/login", json={"email": "real@example.test", "password": PASSWORD}
    )
    assert blocked.status_code == 429


def _unused(_: Session) -> None:  # keeps the Session import honest for type checkers
    return None
