"""AUTH-5 (start) and AUTH-6: role checks and tenant context, tested on a tiny throwaway app so the
dependencies are exercised exactly as real endpoints will use them."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.dependencies import CSRF_HEADER, SESSION_COOKIE, AdminUser, CurrentUser
from app.core.config import get_settings
from app.core.security import derive_csrf_token
from app.db.session import get_db
from app.models import Firm, Role, User
from app.services.auth import create_session
from tests.factories import make_firm, make_user


@pytest.fixture
def mini_app(db_session: Session) -> FastAPI:
    mini = FastAPI()

    @mini.get("/whoami")
    def whoami(ctx: CurrentUser) -> dict[str, str]:
        return {"firm_id": str(ctx.firm_id), "user_id": str(ctx.user.id)}

    @mini.get("/admin-only")
    def admin_only(ctx: AdminUser) -> dict[str, str]:
        return {"firm_id": str(ctx.firm_id)}

    @mini.post("/mutate")
    def mutate(ctx: CurrentUser) -> dict[str, bool]:
        return {"ok": True}

    def _db() -> Iterator[Session]:
        yield db_session

    mini.dependency_overrides[get_db] = _db
    return mini


def client_for(mini_app: FastAPI, db: Session, user: User) -> tuple[TestClient, str]:
    """A client already logged in as `user`, plus that session's CSRF token."""
    _, token = create_session(db, user, get_settings())
    c = TestClient(mini_app)
    c.cookies.set(SESSION_COOKIE, token)
    return c, derive_csrf_token(token, get_settings().secret_key.get_secret_value())


def test_unauthenticated_request_is_401(mini_app: FastAPI) -> None:
    assert TestClient(mini_app).get("/whoami").status_code == 401


def test_staff_gets_403_on_admin_only_route_but_admin_gets_200(
    mini_app: FastAPI, db_session: Session
) -> None:
    firm = make_firm(db_session)
    staff = make_user(db_session, firm, "staff@example.test", Role.STAFF)
    admin = make_user(db_session, firm, "admin@example.test", Role.ADMIN)
    staff_client, _ = client_for(mini_app, db_session, staff)
    admin_client, _ = client_for(mini_app, db_session, admin)
    assert staff_client.get("/admin-only").status_code == 403
    assert admin_client.get("/admin-only").status_code == 200
    assert staff_client.get("/whoami").status_code == 200  # staff can still use normal routes


def test_each_session_sees_only_its_own_firm_id(mini_app: FastAPI, db_session: Session) -> None:
    firm_a = make_firm(db_session, "Firm A")
    firm_b = make_firm(db_session, "Firm B")
    user_a = make_user(db_session, firm_a, "a@example.test")
    user_b = make_user(db_session, firm_b, "b@example.test")
    client_a, _ = client_for(mini_app, db_session, user_a)
    client_b, _ = client_for(mini_app, db_session, user_b)
    assert client_a.get("/whoami").json()["firm_id"] == str(firm_a.id)
    assert client_b.get("/whoami").json()["firm_id"] == str(firm_b.id)


def test_any_new_mutating_route_is_csrf_protected_by_default(
    mini_app: FastAPI, db_session: Session
) -> None:
    firm = make_firm(db_session)
    user = make_user(db_session, firm)
    c, csrf = client_for(mini_app, db_session, user)
    assert c.post("/mutate").status_code == 403
    assert c.post("/mutate", headers={CSRF_HEADER: "bad"}).status_code == 403
    assert c.post("/mutate", headers={CSRF_HEADER: csrf}).status_code == 200


def test_session_for_user_in_another_firm_cannot_be_created_by_the_database(
    db_session: Session,
) -> None:
    """Composite FK (firm_id, user_id): a session cannot claim a firm the user is not in."""
    import uuid

    from sqlalchemy.exc import IntegrityError

    from app.core.clock import utcnow
    from app.models import AuthSession

    firm_a = make_firm(db_session, "Firm A")
    firm_b = make_firm(db_session, "Firm B")
    user_a = make_user(db_session, firm_a)
    now = utcnow()
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            AuthSession(
                firm_id=firm_b.id,
                user_id=user_a.id,
                token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                expires_at=now.replace(year=now.year + 1),
            )
        )
        db_session.flush()
    assert db_session.get(Firm, firm_b.id) is not None
