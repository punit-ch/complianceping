"""AUTH-1 .. AUTH-4 and AUTH-7 through the real HTTP API."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.dependencies import CSRF_HEADER, SESSION_COOKIE
from app.core.clock import utcnow
from app.core.config import Settings, get_settings
from app.core.security import hash_token
from app.main import app
from app.models import AuthSession, Firm, LoginFailure, User
from app.services.firms import create_firm_with_admin

PASSWORD = "correct horse battery staple"


@pytest.fixture
def admin(db_session: Session) -> User:
    _, user = create_firm_with_admin(
        db_session,
        firm_name="Demo & Associates",
        admin_email="Admin@Example.test",
        admin_name="Asha Admin",
        password=PASSWORD,
    )
    return user


def do_login(client: TestClient, email: str = "admin@example.test", password: str = PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def session_row(db: Session) -> AuthSession:
    return db.scalars(select(AuthSession)).one()


# ---- AUTH-1: login ------------------------------------------------------------------------


def test_login_success_returns_user_firm_and_csrf_token(client: TestClient, admin: User) -> None:
    response = do_login(client)
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["email"] == "admin@example.test"
    assert body["user"]["role"] == "admin"
    assert body["firm"]["name"] == "Demo & Associates"
    assert body["firm"]["timezone"] == "Asia/Kolkata"
    assert len(body["csrf_token"]) == 64
    assert "password" not in response.text


def test_login_cookie_is_httponly_samesite_lax(client: TestClient, admin: User) -> None:
    cookie = do_login(client).headers["set-cookie"].lower()
    assert f"{SESSION_COOKIE}=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "secure" not in cookie  # plain-http test environment


def test_login_cookie_is_secure_when_configured(client: TestClient, admin: User) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, cookie_secure=True)
    try:
        cookie = do_login(client).headers["set-cookie"].lower()
    finally:
        app.dependency_overrides.pop(get_settings, None)
    assert "secure" in cookie


def test_only_a_hash_of_the_session_token_is_stored(
    client: TestClient, admin: User, db_session: Session
) -> None:
    do_login(client)
    token = client.cookies[SESSION_COOKIE]
    row = session_row(db_session)
    assert row.token_hash == hash_token(token)
    assert token not in row.token_hash


def test_wrong_password_and_unknown_email_give_identical_responses(
    client: TestClient, admin: User
) -> None:
    wrong_password = do_login(client, password="not the password")
    unknown_email = do_login(client, email="nobody@example.test")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert SESSION_COOKIE not in wrong_password.headers.get("set-cookie", "")


def test_login_email_is_case_insensitive(client: TestClient, admin: User) -> None:
    assert do_login(client, email="  ADMIN@example.TEST ").status_code == 200


def test_inactive_user_cannot_log_in(client: TestClient, admin: User, db_session: Session) -> None:
    admin.is_active = False
    db_session.flush()
    response = do_login(client)
    assert response.status_code == 401
    assert response.json() == do_login(client, password="wrong").json()  # same generic message


def test_user_of_inactive_firm_cannot_log_in(
    client: TestClient, admin: User, db_session: Session
) -> None:
    db_session.get(Firm, admin.firm_id).is_active = False  # type: ignore[union-attr]
    db_session.flush()
    assert do_login(client).status_code == 401


def test_login_rejects_non_json_body_which_blocks_cross_site_form_posts(
    client: TestClient, admin: User
) -> None:
    response = client.post(
        "/api/auth/login", data={"email": "admin@example.test", "password": PASSWORD}
    )
    assert response.status_code == 422


def test_me_requires_a_session(client: TestClient) -> None:
    assert client.get("/api/auth/me").status_code == 401


def test_me_returns_same_csrf_token_as_login(client: TestClient, admin: User) -> None:
    login = do_login(client).json()
    assert client.get("/api/auth/me").json()["csrf_token"] == login["csrf_token"]


def test_garbage_cookie_is_rejected(client: TestClient) -> None:
    client.cookies.set(SESSION_COOKIE, "definitely-not-a-real-token")
    assert client.get("/api/auth/me").status_code == 401


# ---- AUTH-2: logout -----------------------------------------------------------------------


def test_logout_revokes_the_session_server_side(
    client: TestClient, admin: User, db_session: Session
) -> None:
    csrf = do_login(client).json()["csrf_token"]
    old_cookie = client.cookies[SESSION_COOKIE]

    assert client.post("/api/auth/logout", headers={CSRF_HEADER: csrf}).status_code == 204
    assert session_row(db_session).revoked_at is not None

    # Replaying the old cookie (e.g. one an attacker copied earlier) must no longer work.
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, old_cookie)
    assert client.get("/api/auth/me").status_code == 401


# ---- AUTH-3: expiry -----------------------------------------------------------------------


def test_session_idle_longer_than_timeout_is_rejected(
    client: TestClient, admin: User, db_session: Session
) -> None:
    do_login(client)
    db_session.execute(update(AuthSession).values(last_seen_at=utcnow() - timedelta(hours=9)))
    db_session.flush()
    assert client.get("/api/auth/me").status_code == 401


def test_activity_within_timeout_keeps_session_alive_and_refreshes_last_seen(
    client: TestClient, admin: User, db_session: Session
) -> None:
    do_login(client)
    stale = utcnow() - timedelta(minutes=30)
    db_session.execute(update(AuthSession).values(last_seen_at=stale))
    db_session.flush()
    assert client.get("/api/auth/me").status_code == 200
    db_session.expire_all()
    assert session_row(db_session).last_seen_at > stale + timedelta(minutes=20)


def test_session_past_absolute_expiry_is_rejected_even_if_recently_active(
    client: TestClient, admin: User, db_session: Session
) -> None:
    do_login(client)
    now = utcnow()
    db_session.execute(
        update(AuthSession).values(
            created_at=now - timedelta(days=8), expires_at=now - timedelta(days=1), last_seen_at=now
        )
    )
    db_session.flush()
    assert client.get("/api/auth/me").status_code == 401


def test_deactivating_a_user_ends_their_existing_session(
    client: TestClient, admin: User, db_session: Session
) -> None:
    do_login(client)
    admin.is_active = False
    db_session.flush()
    assert client.get("/api/auth/me").status_code == 401


# ---- AUTH-4: CSRF -------------------------------------------------------------------------


def test_state_changing_request_without_csrf_header_is_rejected_and_has_no_effect(
    client: TestClient, admin: User, db_session: Session
) -> None:
    do_login(client)
    assert client.post("/api/auth/logout").status_code == 403
    assert session_row(db_session).revoked_at is None


def test_state_changing_request_with_wrong_csrf_token_is_rejected(
    client: TestClient, admin: User
) -> None:
    do_login(client)
    assert client.post("/api/auth/logout", headers={CSRF_HEADER: "0" * 64}).status_code == 403


def test_csrf_token_from_another_session_is_rejected(client: TestClient, admin: User) -> None:
    first = do_login(client).json()["csrf_token"]
    client.cookies.clear()
    do_login(client)  # a second, different session
    assert client.post("/api/auth/logout", headers={CSRF_HEADER: first}).status_code == 403


# ---- AUTH-7: rate limiting ----------------------------------------------------------------


def test_repeated_failures_lock_out_further_attempts_even_with_the_right_password(
    client: TestClient, admin: User
) -> None:
    for _ in range(5):
        assert do_login(client, password="wrong password").status_code == 401
    blocked = do_login(client)  # correct password, but the limiter fires first
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) == 15 * 60
    assert SESSION_COOKIE not in blocked.headers.get("set-cookie", "")


def test_a_locked_out_unknown_email_looks_the_same_as_a_locked_out_real_one(
    client: TestClient, admin: User
) -> None:
    for _ in range(5):
        do_login(client, email="ghost@example.test", password="x")
    assert do_login(client, email="ghost@example.test", password="x").status_code == 429


def test_failed_attempts_are_recorded_without_the_plain_email(
    client: TestClient, admin: User, db_session: Session
) -> None:
    do_login(client, password="wrong password")
    failure = db_session.scalars(select(LoginFailure)).one()
    assert "admin@example.test" not in (failure.identifier_hash + failure.ip_address)
    assert len(failure.identifier_hash) == 64
