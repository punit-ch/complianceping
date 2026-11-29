"""User management: admin-only changes, last-admin protection, session revocation, audit trail."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.main import app
from app.models import AuditLog, AuthSession, LoginFailure, Role, User
from tests.factories import make_user
from tests.tenancy import AuthedClient, Tenants

GOOD = "a-brand-new-password-1"
NEW_STAFF = {
    "email": "New.Staff@Example.test",
    "full_name": "Nita Staff",
    "role": "staff",
    "password": GOOD,
}


def audit_actions(db: Session) -> list[str]:
    return [
        a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.created_at, AuditLog.id))
    ]


def login(email: str, password: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


# ---- listing ------------------------------------------------------------------------------


def test_any_logged_in_user_can_list_their_own_firms_users_only(tenants: Tenants) -> None:
    for caller in (tenants.a.api, tenants.a.staff_api):
        body = caller.get("/api/users").json()
        assert sorted(u["email"] for u in body) == ["admin-a@example.test", "staff-a@example.test"]
        assert "password_hash" not in str(body)
    assert tenants.b.api.get("/api/users").json()[0]["email"].endswith("-b@example.test")


# ---- create -------------------------------------------------------------------------------


def test_admin_creates_a_user_who_can_then_log_in(tenants: Tenants, db_session: Session) -> None:
    response = tenants.a.api.post("/api/users", json=NEW_STAFF)
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new.staff@example.test" and body["role"] == "staff"
    assert body["is_active"] is True
    created = db_session.get(User, body["id"])
    assert created is not None and created.firm_id == tenants.a.firm.id
    assert created.password_hash != GOOD and verify_password(GOOD, created.password_hash)
    assert (
        login("new.staff@example.test", GOOD).get("/api/auth/me").json()["firm"]["name"] == "Firm A"
    )


def test_staff_cannot_create_users(tenants: Tenants) -> None:
    assert tenants.a.staff_api.post("/api/users", json=NEW_STAFF).status_code == 403


@pytest.mark.parametrize(
    ("override", "status"),
    [
        ({"password": "short"}, 422),
        ({"role": "owner"}, 422),
        ({"email": "nope"}, 422),
        ({"full_name": "  "}, 422),
        ({"firm_id": str(uuid.uuid4())}, 422),  # client-supplied tenant id is rejected, not ignored
        ({"is_active": False}, 422),
    ],
)
def test_invalid_user_input_is_rejected(
    tenants: Tenants, override: dict[str, object], status: int
) -> None:
    assert tenants.a.api.post("/api/users", json={**NEW_STAFF, **override}).status_code == status


def test_duplicate_email_is_refused_case_insensitively_even_across_firms(tenants: Tenants) -> None:
    assert (
        tenants.a.api.post(
            "/api/users", json={**NEW_STAFF, "email": "ADMIN-A@example.test"}
        ).status_code
        == 409
    )
    assert (
        tenants.a.api.post(
            "/api/users", json={**NEW_STAFF, "email": "staff-b@example.test"}
        ).status_code
        == 409
    )


def test_creating_a_user_writes_an_audit_entry_without_the_password(
    tenants: Tenants, db_session: Session
) -> None:
    created = tenants.a.api.post("/api/users", json=NEW_STAFF).json()
    entry = db_session.scalars(select(AuditLog).where(AuditLog.action == "user.created")).one()
    assert entry.firm_id == tenants.a.firm.id
    assert entry.actor_user_id == tenants.a.admin.id
    assert str(entry.entity_id) == created["id"]
    assert entry.details == {"email": "new.staff@example.test", "role": "staff"}
    assert GOOD not in str(entry.details)


# ---- update -------------------------------------------------------------------------------


def test_admin_can_rename_and_change_role(tenants: Tenants) -> None:
    uid = tenants.a.staff.id
    body = tenants.a.api.patch(
        f"/api/users/{uid}", json={"full_name": "Renamed", "role": "admin"}
    ).json()
    assert (body["full_name"], body["role"]) == ("Renamed", "admin")


def test_staff_cannot_update_users(tenants: Tenants) -> None:
    assert (
        tenants.a.staff_api.patch(
            f"/api/users/{tenants.a.staff.id}", json={"full_name": "X"}
        ).status_code
        == 403
    )


@pytest.mark.parametrize("field", ["full_name", "role", "is_active"])
def test_update_fields_cannot_be_nulled(tenants: Tenants, field: str) -> None:
    assert (
        tenants.a.api.patch(f"/api/users/{tenants.a.staff.id}", json={field: None}).status_code
        == 422
    )


def test_email_cannot_be_changed_through_update(tenants: Tenants) -> None:
    r = tenants.a.api.patch(f"/api/users/{tenants.a.staff.id}", json={"email": "evil@example.test"})
    assert r.status_code == 422


# ---- last admin / self protection ---------------------------------------------------------


def test_the_only_admin_cannot_be_demoted(tenants: Tenants) -> None:
    r = tenants.a.api.patch(f"/api/users/{tenants.a.admin.id}", json={"role": "staff"})
    assert r.status_code == 409 and "at least one active administrator" in r.json()["detail"]


def test_an_admin_can_step_down_once_another_active_admin_exists(
    tenants: Tenants, db_session: Session
) -> None:
    make_user(db_session, tenants.a.firm, "admin2-a@example.test", Role.ADMIN)
    r = tenants.a.api.patch(f"/api/users/{tenants.a.admin.id}", json={"role": "staff"})
    assert r.status_code == 200


def test_an_inactive_second_admin_does_not_count_as_a_spare(
    tenants: Tenants, db_session: Session
) -> None:
    spare = make_user(db_session, tenants.a.firm, "admin2-a@example.test", Role.ADMIN)
    spare.is_active = False
    db_session.flush()
    assert (
        tenants.a.api.patch(f"/api/users/{tenants.a.admin.id}", json={"role": "staff"}).status_code
        == 409
    )


def test_nobody_can_deactivate_themselves_even_with_another_admin_present(
    tenants: Tenants, db_session: Session
) -> None:
    make_user(db_session, tenants.a.firm, "admin2-a@example.test", Role.ADMIN)
    r = tenants.a.api.patch(f"/api/users/{tenants.a.admin.id}", json={"is_active": False})
    assert r.status_code == 409 and "own account" in r.json()["detail"]


def test_demoting_a_staff_member_is_not_blocked_by_the_admin_rule(tenants: Tenants) -> None:
    r = tenants.a.api.patch(f"/api/users/{tenants.a.staff.id}", json={"role": "staff"})
    assert r.status_code == 200  # no-op, and certainly not a 409


# ---- deactivation revokes access ----------------------------------------------------------


def test_deactivating_a_user_logs_them_out_everywhere_and_reactivation_does_not_resurrect_sessions(
    tenants: Tenants, db_session: Session
) -> None:
    uid = tenants.a.staff.id
    assert tenants.a.staff_api.get("/api/users").status_code == 200

    assert tenants.a.api.patch(f"/api/users/{uid}", json={"is_active": False}).status_code == 200
    assert tenants.a.staff_api.get("/api/users").status_code == 401
    assert all(
        s.revoked_at is not None
        for s in db_session.scalars(select(AuthSession).where(AuthSession.user_id == uid))
    )

    assert tenants.a.api.patch(f"/api/users/{uid}", json={"is_active": True}).status_code == 200
    assert tenants.a.staff_api.get("/api/users").status_code == 401  # the OLD session stays dead
    assert audit_actions(db_session)[-2:] == ["user.deactivated", "user.reactivated"]


def test_a_deactivated_user_cannot_log_in(tenants: Tenants) -> None:
    tenants.a.api.post("/api/users", json=NEW_STAFF)
    uid = next(
        u["id"]
        for u in tenants.a.api.get("/api/users").json()
        if u["email"].startswith("new.staff")
    )
    tenants.a.api.patch(f"/api/users/{uid}", json={"is_active": False})
    r = TestClient(app).post(
        "/api/auth/login", json={"email": "new.staff@example.test", "password": GOOD}
    )
    assert r.status_code == 401


# ---- reset password (admin) ---------------------------------------------------------------


def test_admin_reset_changes_the_password_and_ends_the_users_sessions(
    tenants: Tenants, db_session: Session
) -> None:
    db_session.get(User, tenants.a.staff.id).password_hash = hash_password("old-password-12345")  # type: ignore[union-attr]
    db_session.flush()
    r = tenants.a.api.post(
        f"/api/users/{tenants.a.staff.id}/reset-password", json={"new_password": GOOD}
    )
    assert r.status_code == 204
    assert tenants.a.staff_api.get("/api/users").status_code == 401
    anon = TestClient(app)
    assert (
        anon.post(
            "/api/auth/login",
            json={"email": "staff-a@example.test", "password": "old-password-12345"},
        ).status_code
        == 401
    )
    assert (
        anon.post(
            "/api/auth/login", json={"email": "staff-a@example.test", "password": GOOD}
        ).status_code
        == 200
    )
    assert "user.password_reset" in audit_actions(db_session)


def test_reset_rules(tenants: Tenants) -> None:
    sid = tenants.a.staff.id
    assert (
        tenants.a.staff_api.post(
            f"/api/users/{sid}/reset-password", json={"new_password": GOOD}
        ).status_code
        == 403
    )
    assert (
        tenants.a.api.post(
            f"/api/users/{sid}/reset-password", json={"new_password": "short"}
        ).status_code
        == 422
    )
    own = tenants.a.api.post(
        f"/api/users/{tenants.a.admin.id}/reset-password", json={"new_password": GOOD}
    )
    assert own.status_code == 409  # admins use "change password" for themselves


# ---- change own password ------------------------------------------------------------------


@pytest.fixture
def pw_user(tenants: Tenants, db_session: Session) -> AuthedClient:
    tenants.a.staff.password_hash = hash_password("current-password-1")
    db_session.flush()
    return tenants.a.staff_api


def test_change_password_success_keeps_this_session_and_ends_the_others(
    tenants: Tenants, db_session: Session, pw_user: AuthedClient
) -> None:
    other_device = AuthedClient(db_session, tenants.a.staff)
    assert other_device.get("/api/users").status_code == 200
    r = pw_user.post(
        "/api/auth/change-password",
        json={"current_password": "current-password-1", "new_password": GOOD},
    )
    assert r.status_code == 204
    assert (
        pw_user.get("/api/users").status_code == 200
    )  # the device that changed it stays signed in
    assert other_device.get("/api/users").status_code == 401  # every other device is signed out
    anon = TestClient(app)
    assert (
        anon.post(
            "/api/auth/login",
            json={"email": "staff-a@example.test", "password": "current-password-1"},
        ).status_code
        == 401
    )
    assert (
        anon.post(
            "/api/auth/login", json={"email": "staff-a@example.test", "password": GOOD}
        ).status_code
        == 200
    )


def test_wrong_current_password_is_400_not_401_and_is_counted(
    pw_user: AuthedClient, db_session: Session
) -> None:
    r = pw_user.post(
        "/api/auth/change-password",
        json={"current_password": "nope-nope-nope-1", "new_password": GOOD},
    )
    assert r.status_code == 400  # 401 would make the frontend think the session expired
    assert r.json()["detail"] == "Current password is incorrect"
    assert db_session.scalars(select(LoginFailure)).all() != []
    assert pw_user.get("/api/users").status_code == 200  # still signed in


def test_guessing_the_current_password_is_rate_limited(pw_user: AuthedClient) -> None:
    for _ in range(5):
        pw_user.post(
            "/api/auth/change-password",
            json={"current_password": "wrong-wrong-1", "new_password": GOOD},
        )
    blocked = pw_user.post(
        "/api/auth/change-password",
        json={"current_password": "current-password-1", "new_password": GOOD},
    )
    assert blocked.status_code == 429


@pytest.mark.parametrize("new", ["short", "current-password-1"])
def test_new_password_must_be_strong_and_different(pw_user: AuthedClient, new: str) -> None:
    r = pw_user.post(
        "/api/auth/change-password",
        json={"current_password": "current-password-1", "new_password": new},
    )
    assert r.status_code == 422


# ---- tenant isolation ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", "/api/users/{id}", {"full_name": "Hijacked"}),
        ("POST", "/api/users/{id}/reset-password", {"new_password": GOOD}),
    ],
)
def test_other_firms_user_looks_exactly_like_a_missing_user(
    tenants: Tenants, method: str, path: str, body: dict[str, str]
) -> None:
    cross = tenants.b.api.request(method, path.format(id=tenants.a.staff.id), json=body)
    missing = tenants.b.api.request(method, path.format(id=uuid.uuid4()), json=body)
    assert cross.status_code == 404
    assert (cross.status_code, cross.json()) == (missing.status_code, missing.json())


def test_failed_cross_firm_attempts_change_nothing(tenants: Tenants, db_session: Session) -> None:
    before = tenants.a.staff.password_hash
    tenants.b.api.patch(f"/api/users/{tenants.a.staff.id}", json={"is_active": False})
    tenants.b.api.post(
        f"/api/users/{tenants.a.staff.id}/reset-password", json={"new_password": GOOD}
    )
    db_session.refresh(tenants.a.staff)
    assert tenants.a.staff.is_active is True and tenants.a.staff.password_hash == before
    assert tenants.a.staff_api.get("/api/users").status_code == 200
