"""Which compliance types apply to which clients (clients do not all follow the same rules)."""

import contextlib
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import cli
from app.core.clock import utcnow
from app.models import AuditLog, ClientComplianceType, ComplianceType
from tests.factories import make_client
from tests.tenancy import AuthedClient, Tenants


def new_type(api: AuthedClient, name: str, frequency: str = "monthly") -> dict[str, object]:
    r = api.post("/api/compliance-types", json={"name": name, "frequency": frequency})
    assert r.status_code == 201, r.text
    return r.json()


def put(api: AuthedClient, client_id: object, ids: list[object]):  # type: ignore[no-untyped-def]
    return api.request("PUT", f"/api/clients/{client_id}/compliance-types", json={"type_ids": ids})


def codes(response) -> list[str]:  # type: ignore[no-untyped-def]
    return sorted(t["code"] for t in response.json())


# ---- per-client ---------------------------------------------------------------------------


def test_a_client_starts_with_no_types_and_staff_can_assign_them(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    monthly, annual = (
        new_type(tenants.a.api, "Monthly"),
        new_type(tenants.a.api, "Annual", "annual"),
    )
    assert tenants.a.staff_api.get(f"/api/clients/{c.id}/compliance-types").json() == []
    r = put(
        tenants.a.staff_api, c.id, [monthly["id"], annual["id"]]
    )  # staff manage clients, so they may
    assert r.status_code == 200 and codes(r) == ["annual", "monthly"]
    assert codes(tenants.a.api.get(f"/api/clients/{c.id}/compliance-types")) == [
        "annual",
        "monthly",
    ]


def test_put_replaces_the_set_adding_and_removing_and_is_idempotent(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    a, b, d = (new_type(tenants.a.api, n) for n in ("Alpha", "Beta", "Delta"))
    put(tenants.a.api, c.id, [a["id"], b["id"]])
    r = put(tenants.a.api, c.id, [b["id"], d["id"]])
    assert codes(r) == ["beta", "delta"]  # alpha removed, delta added, beta kept
    put(tenants.a.api, c.id, [b["id"], d["id"], d["id"]])  # repeating an id is harmless
    entries = db_session.scalars(
        select(AuditLog)
        .where(AuditLog.action == "client.compliance_types_updated")
        .order_by(AuditLog.created_at)
    ).all()
    assert len(entries) == 2  # the no-op repeat wrote nothing
    assert entries[1].details == {"added": ["delta"], "removed": ["alpha"]}
    assert put(tenants.a.api, c.id, []).json() == []  # clearing is allowed


def test_unknown_or_other_firms_type_ids_are_refused_without_changing_anything(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    mine, theirs = new_type(tenants.a.api, "Mine"), new_type(tenants.b.api, "Theirs")
    put(tenants.a.api, c.id, [mine["id"]])
    for bad in (theirs["id"], str(uuid.uuid4())):
        r = put(tenants.a.api, c.id, [mine["id"], bad])
        assert r.status_code == 422, bad
    assert codes(tenants.a.api.get(f"/api/clients/{c.id}/compliance-types")) == ["mine"]


def test_inactive_types_cannot_be_newly_assigned_but_existing_assignments_survive(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    old, other = new_type(tenants.a.api, "Old"), new_type(tenants.a.api, "Other")
    put(tenants.a.api, c.id, [old["id"]])
    tenants.a.api.patch(f"/api/compliance-types/{old['id']}", json={"is_active": False})
    assert (
        put(tenants.a.api, c.id, [old["id"], other["id"]]).status_code == 200
    )  # old stays, other added
    third = new_type(tenants.a.api, "Third")
    tenants.a.api.patch(f"/api/compliance-types/{third['id']}", json={"is_active": False})
    assert put(tenants.a.api, c.id, [old["id"], other["id"], third["id"]]).status_code == 409


def test_archived_clients_cannot_have_their_types_edited(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm, archived_at=utcnow())
    t = new_type(tenants.a.api, "Monthly")
    assert put(tenants.a.api, c.id, [t["id"]]).status_code == 409


def test_other_firms_client_looks_exactly_like_a_missing_client(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    t = new_type(tenants.b.api, "B Type")
    cross = put(tenants.b.api, c.id, [t["id"]])
    missing = put(tenants.b.api, uuid.uuid4(), [t["id"]])
    assert cross.status_code == 404 and (cross.status_code, cross.json()) == (
        missing.status_code,
        missing.json(),
    )
    assert tenants.b.api.get(f"/api/clients/{c.id}/compliance-types").status_code == 404


# ---- bulk apply ---------------------------------------------------------------------------


@pytest.fixture
def firm_a_clients(tenants: Tenants, db_session: Session) -> None:
    f = tenants.a.firm
    make_client(db_session, f, "Company One", "company")
    make_client(db_session, f, "Company Two", "company")
    make_client(db_session, f, "Person One", "individual")
    make_client(db_session, f, "Archived Co", "company", archived_at=utcnow())


def test_apply_to_all_active_clients_skips_archived_ones(
    tenants: Tenants, firm_a_clients: None
) -> None:
    t = new_type(tenants.a.api, "Monthly")
    r = tenants.a.api.post(
        f"/api/compliance-types/{t['id']}/applicability", json={"all_active": True}
    )
    assert r.json() == {"matched_clients": 3, "added": 3, "already_applied": 0}
    assert tenants.a.api.get("/api/compliance-types").json()[0]["client_count"] == 3


def test_apply_by_client_type_only_touches_those_types(
    tenants: Tenants, firm_a_clients: None
) -> None:
    t = new_type(tenants.a.api, "Companies only")
    r = tenants.a.api.post(
        f"/api/compliance-types/{t['id']}/applicability", json={"client_types": ["company"]}
    )
    assert r.json() == {
        "matched_clients": 2,
        "added": 2,
        "already_applied": 0,
    }  # archived company excluded


def test_applying_twice_is_idempotent_and_reports_what_was_already_there(
    tenants: Tenants, firm_a_clients: None, db_session: Session
) -> None:
    t = new_type(tenants.a.api, "Monthly")
    url = f"/api/compliance-types/{t['id']}/applicability"
    tenants.a.api.post(url, json={"client_types": ["company"]})
    r = tenants.a.api.post(url, json={"all_active": True})
    assert r.json() == {"matched_clients": 3, "added": 1, "already_applied": 2}
    again = tenants.a.api.post(url, json={"all_active": True}).json()
    assert again["added"] == 0 and again["already_applied"] == 3
    rows = db_session.scalars(
        select(ClientComplianceType).where(ClientComplianceType.firm_id == tenants.a.firm.id)
    ).all()
    assert len(rows) == 3  # never duplicated


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"all_active": False},
        {"all_active": True, "client_types": ["llp"]},
        {"client_types": []},
        {"client_types": ["spaceship"]},
        {"client_ids": []},
    ],
)
def test_bulk_apply_needs_exactly_one_valid_selector(
    tenants: Tenants, body: dict[str, object]
) -> None:
    t = new_type(tenants.a.api, "Monthly")
    assert (
        tenants.a.api.post(f"/api/compliance-types/{t['id']}/applicability", json=body).status_code
        == 422
    )


def test_bulk_apply_is_admin_only_and_blocked_for_inactive_types(tenants: Tenants) -> None:
    t = new_type(tenants.a.api, "Monthly")
    url = f"/api/compliance-types/{t['id']}/applicability"
    assert tenants.a.staff_api.post(url, json={"all_active": True}).status_code == 403
    tenants.a.api.patch(f"/api/compliance-types/{t['id']}", json={"is_active": False})
    assert tenants.a.api.post(url, json={"all_active": True}).status_code == 409


def test_bulk_apply_never_touches_another_firms_clients(
    tenants: Tenants, firm_a_clients: None, db_session: Session
) -> None:
    make_client(db_session, tenants.b.firm, "B Company", "company")
    t = new_type(tenants.a.api, "Monthly")
    tenants.a.api.post(f"/api/compliance-types/{t['id']}/applicability", json={"all_active": True})
    owners = {r.firm_id for r in db_session.scalars(select(ClientComplianceType))}
    assert owners == {tenants.a.firm.id}


def test_bulk_apply_is_audited_without_client_names(
    tenants: Tenants, firm_a_clients: None, db_session: Session
) -> None:
    t = new_type(tenants.a.api, "Monthly")
    tenants.a.api.post(
        f"/api/compliance-types/{t['id']}/applicability", json={"client_types": ["company"]}
    )
    entry = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "compliance_type.applied")
    ).one()
    assert entry.details == {
        "code": "monthly",
        "selector": ["company"],
        "matched_clients": 2,
        "added": 2,
    }
    assert "Company" not in str(entry.details)


def test_archiving_a_client_removes_it_from_the_types_client_count(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    t = new_type(tenants.a.api, "Monthly")
    put(tenants.a.api, c.id, [t["id"]])
    assert tenants.a.api.get("/api/compliance-types").json()[0]["client_count"] == 1
    tenants.a.api.post(f"/api/clients/{c.id}/archive")
    assert tenants.a.api.get("/api/compliance-types").json()[0]["client_count"] == 0


# ---- database guarantees ------------------------------------------------------------------


def test_database_refuses_cross_firm_and_duplicate_applicability(
    tenants: Tenants, db_session: Session
) -> None:
    client_a = make_client(db_session, tenants.a.firm)
    type_a = ComplianceType(firm_id=tenants.a.firm.id, code="a-type", name="A", frequency="annual")
    type_b = ComplianceType(firm_id=tenants.b.firm.id, code="b-type", name="B", frequency="annual")
    db_session.add_all([type_a, type_b])
    db_session.flush()

    def link(firm_id: uuid.UUID, client_id: uuid.UUID, type_id: uuid.UUID) -> None:
        db_session.add(
            ClientComplianceType(firm_id=firm_id, client_id=client_id, compliance_type_id=type_id)
        )
        db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        link(tenants.a.firm.id, client_a.id, type_b.id)  # A's client + B's type
    with pytest.raises(IntegrityError), db_session.begin_nested():
        link(tenants.b.firm.id, client_a.id, type_b.id)  # B's firm id + A's client
    link(tenants.a.firm.id, client_a.id, type_a.id)
    with pytest.raises(IntegrityError), db_session.begin_nested():
        link(tenants.a.firm.id, client_a.id, type_a.id)  # the same pair twice


# ---- seed-demo command --------------------------------------------------------------------


def test_seed_demo_command_creates_flagged_data_only_when_run_and_only_once(
    tenants: Tenants,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        cli, "get_session_factory", lambda: lambda: contextlib.nullcontext(db_session)
    )
    assert tenants.a.api.get("/api/compliance-types").json() == []  # nothing before the command

    assert cli.main(["seed-demo", "--admin-email", "ADMIN-A@example.test"]) == 0
    out = capsys.readouterr().out
    assert "Created 3 DEMO compliance types" in out and "NOT real deadlines" in out
    assert all(t["is_demo"] for t in tenants.a.api.get("/api/compliance-types").json())

    assert cli.main(["seed-demo", "--admin-email", "admin-a@example.test"]) == 0
    assert "already exists" in capsys.readouterr().out
    assert len(tenants.a.api.get("/api/compliance-types").json()) == 3

    assert cli.main(["seed-demo", "--admin-email", "nobody@example.test"]) == 1
    assert tenants.b.api.get("/api/compliance-types").json() == []
