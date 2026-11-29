"""AUTH-5: one firm must never see or touch another firm's data.

Pattern to copy for every new tenant-owned resource: build `tenants`, create a row for firm A,
then prove firm B gets exactly the same 404 it would get for an id that does not exist.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import Client
from tests.factories import make_client
from tests.tenancy import Tenants

# Tables that legitimately have no firm_id. Anything else must carry one (see last test).
NON_TENANT_TABLES = {"firms", "login_failures"}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/clients/{id}", None),
        ("PATCH", "/api/clients/{id}", {"name": "Hijacked"}),
        ("POST", "/api/clients/{id}/archive", None),
        ("POST", "/api/clients/{id}/restore", None),
    ],
)
@pytest.mark.parametrize("caller", ["api", "staff_api"])
def test_other_firms_client_looks_exactly_like_a_missing_client(
    tenants: Tenants,
    db_session: Session,
    method: str,
    path: str,
    body: dict[str, str] | None,
    caller: str,
) -> None:
    victim = make_client(db_session, tenants.a.firm, "Firm A Secret Client")
    attacker = getattr(tenants.b, caller)
    kwargs = {"json": body} if body else {}

    cross = attacker.request(method, path.format(id=victim.id), **kwargs)
    missing = attacker.request(method, path.format(id=uuid.uuid4()), **kwargs)

    assert cross.status_code == 404
    assert (cross.status_code, cross.json()) == (missing.status_code, missing.json())  # no oracle
    assert "Secret" not in cross.text


def test_failed_cross_firm_writes_leave_the_data_untouched(
    tenants: Tenants, db_session: Session
) -> None:
    victim = make_client(db_session, tenants.a.firm, "Original Name")
    tenants.b.api.patch(f"/api/clients/{victim.id}", json={"name": "Hijacked"})
    tenants.b.api.post(f"/api/clients/{victim.id}/archive")
    db_session.refresh(victim)
    assert victim.name == "Original Name"
    assert victim.archived_at is None


def test_lists_and_search_never_include_another_firms_clients(
    tenants: Tenants, db_session: Session
) -> None:
    make_client(db_session, tenants.a.firm, "Zebra Exports", email="zebra@a.example.com")
    for query in ("", "?search=Zebra", "?search=zebra@a.example.com", "?status=all"):
        body = tenants.b.api.get(f"/api/clients{query}").json()
        assert body["total"] == 0 and body["items"] == [], query
    assert tenants.a.api.get("/api/clients?search=Zebra").json()["total"] == 1


def test_each_firm_sees_only_its_own_clients(tenants: Tenants, db_session: Session) -> None:
    make_client(db_session, tenants.a.firm, "A One")
    make_client(db_session, tenants.b.firm, "B One")
    assert [i["name"] for i in tenants.a.api.get("/api/clients").json()["items"]] == ["A One"]
    assert [i["name"] for i in tenants.b.api.get("/api/clients").json()["items"]] == ["B One"]


def test_cannot_assign_a_client_to_a_user_of_another_firm_via_the_api(tenants: Tenants) -> None:
    payload = {"name": "X", "client_type": "llp", "assigned_user_id": str(tenants.b.staff.id)}
    assert tenants.a.api.post("/api/clients", json=payload).status_code == 422


def test_database_itself_refuses_a_cross_firm_assignee(
    tenants: Tenants, db_session: Session
) -> None:
    """Even if application code were buggy, the composite foreign key blocks the link."""
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            Client(
                firm_id=tenants.a.firm.id,
                name="Bad Link",
                client_type="llp",
                assigned_user_id=tenants.b.staff.id,
            )
        )
        db_session.flush()


def test_every_table_except_known_exceptions_is_tenant_scoped() -> None:
    """Guardrail for future tables: forgetting firm_id fails the build instead of leaking data."""
    for name, table in Base.metadata.tables.items():
        if name in NON_TENANT_TABLES:
            continue
        assert "firm_id" in table.columns, f"{name} has no firm_id column"
        assert not table.columns["firm_id"].nullable, f"{name}.firm_id must be NOT NULL"
