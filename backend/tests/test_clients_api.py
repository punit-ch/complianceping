"""CLI-1 .. CLI-3 through the HTTP API."""

import pytest
from sqlalchemy.orm import Session

from app.models import Client
from tests.factories import make_client
from tests.tenancy import Tenants

VALID = {"name": "Sharma Textiles", "client_type": "proprietorship"}


# ---- create / read ------------------------------------------------------------------------


def test_create_client_normalises_input_and_uses_the_callers_firm(
    tenants: Tenants, db_session: Session
) -> None:
    response = tenants.a.api.post(
        "/api/clients",
        json={
            "name": "  Sharma Textiles ",
            "client_type": "llp",
            "email": " Owner@Sharma.Example.com ",
            "phone": "+91 98765 43210",
            "notes": "GST monthly filer",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Sharma Textiles"
    assert body["email"] == "owner@sharma.example.com"
    assert body["archived_at"] is None
    stored = db_session.get(Client, body["id"])
    assert stored is not None and stored.firm_id == tenants.a.firm.id


def test_staff_can_create_update_and_archive_clients(tenants: Tenants) -> None:
    created = tenants.a.staff_api.post("/api/clients", json=VALID)
    assert created.status_code == 201
    cid = created.json()["id"]
    assert tenants.a.staff_api.patch(f"/api/clients/{cid}", json={"notes": "n"}).status_code == 200
    assert tenants.a.staff_api.post(f"/api/clients/{cid}/archive").status_code == 200


def test_client_supplied_firm_id_is_rejected_not_ignored(tenants: Tenants) -> None:
    response = tenants.a.api.post("/api/clients", json={**VALID, "firm_id": str(tenants.b.firm.id)})
    assert response.status_code == 422


def test_client_endpoints_require_login(client: object) -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    anonymous = TestClient(app)
    assert anonymous.get("/api/clients").status_code == 401
    assert anonymous.post("/api/clients", json=VALID).status_code == 401


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "   ", "client_type": "llp"},
        {"name": "X", "client_type": "spaceship"},
        {"name": "X", "client_type": "llp", "email": "not-an-email"},
        {"name": "X", "client_type": "llp", "phone": "call me maybe"},
        {"name": "X", "client_type": "llp", "notes": "n" * 5001},
        {"name": "x" * 201, "client_type": "llp"},
        {"client_type": "llp"},
    ],
)
def test_invalid_client_input_is_rejected(tenants: Tenants, bad: dict[str, str]) -> None:
    assert tenants.a.api.post("/api/clients", json=bad).status_code == 422


def test_blank_email_and_phone_are_stored_as_null(tenants: Tenants) -> None:
    body = tenants.a.api.post("/api/clients", json={**VALID, "email": "  ", "phone": ""}).json()
    assert body["email"] is None and body["phone"] is None


def test_read_single_client(tenants: Tenants, db_session: Session) -> None:
    c = make_client(db_session, tenants.a.firm, "Read Me")
    assert tenants.a.api.get(f"/api/clients/{c.id}").json()["name"] == "Read Me"


def test_malformed_id_is_422_not_a_server_error(tenants: Tenants) -> None:
    assert tenants.a.api.get("/api/clients/not-a-uuid").status_code == 422


# ---- update / archive ---------------------------------------------------------------------


def test_patch_changes_only_the_fields_sent_and_null_clears_optional_fields(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm, "Old", email="old@example.com", notes="keep")
    response = tenants.a.api.patch(f"/api/clients/{c.id}", json={"name": "New", "email": None})
    body = response.json()
    assert response.status_code == 200
    assert (body["name"], body["email"], body["notes"]) == ("New", None, "keep")


@pytest.mark.parametrize("field", ["name", "client_type"])
def test_required_fields_cannot_be_cleared(
    tenants: Tenants, db_session: Session, field: str
) -> None:
    c = make_client(db_session, tenants.a.firm)
    assert tenants.a.api.patch(f"/api/clients/{c.id}", json={field: None}).status_code == 422


def test_archive_hides_from_default_list_and_restore_brings_back(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm, "Soon Archived")
    api = tenants.a.api
    archived = api.post(f"/api/clients/{c.id}/archive").json()
    assert archived["archived_at"] is not None
    assert api.get("/api/clients").json()["total"] == 0
    assert api.get("/api/clients?status=archived").json()["total"] == 1
    assert api.post(f"/api/clients/{c.id}/restore").json()["archived_at"] is None
    assert api.get("/api/clients").json()["total"] == 1


def test_archive_and_restore_are_idempotent_and_row_is_never_deleted(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    first = tenants.a.api.post(f"/api/clients/{c.id}/archive").json()["archived_at"]
    again = tenants.a.api.post(f"/api/clients/{c.id}/archive").json()["archived_at"]
    assert first == again
    assert tenants.a.api.post(f"/api/clients/{c.id}/restore").status_code == 200
    assert tenants.a.api.post(f"/api/clients/{c.id}/restore").status_code == 200
    assert db_session.get(Client, c.id) is not None


def test_archived_client_cannot_be_edited_until_restored(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    tenants.a.api.post(f"/api/clients/{c.id}/archive")
    assert tenants.a.api.patch(f"/api/clients/{c.id}", json={"notes": "x"}).status_code == 409


# ---- assignment (CLI-3) -------------------------------------------------------------------


def test_assign_and_unassign_a_staff_member_of_the_same_firm(
    tenants: Tenants, db_session: Session
) -> None:
    c = make_client(db_session, tenants.a.firm)
    uid = str(tenants.a.staff.id)
    assert (
        tenants.a.api.patch(f"/api/clients/{c.id}", json={"assigned_user_id": uid}).json()[
            "assigned_user_id"
        ]
        == uid
    )
    cleared = tenants.a.api.patch(f"/api/clients/{c.id}", json={"assigned_user_id": None})
    assert cleared.json()["assigned_user_id"] is None


def test_cannot_assign_to_an_inactive_user(tenants: Tenants, db_session: Session) -> None:
    tenants.a.staff.is_active = False
    db_session.flush()
    response = tenants.a.api.post(
        "/api/clients", json={**VALID, "assigned_user_id": str(tenants.a.staff.id)}
    )
    assert response.status_code == 422


# ---- list: search, filters, sorting, pagination (CLI-2) -----------------------------------


@pytest.fixture
def sample(tenants: Tenants, db_session: Session) -> Tenants:
    f = tenants.a.firm
    make_client(db_session, f, "Bharat Steel", "company", email="accounts@bharatsteel.example.com")
    make_client(db_session, f, "Meera Joshi", "individual", phone="+91 99999 11111")
    make_client(db_session, f, "Joshi & Sons", "partnership", assigned_user_id=tenants.a.staff.id)
    make_client(db_session, f, "100% Organic", "proprietorship")
    return tenants


def names(response: object) -> list[str]:
    return [i["name"] for i in response.json()["items"]]  # type: ignore[attr-defined]


def test_search_matches_name_email_and_phone_case_insensitively(sample: Tenants) -> None:
    api = sample.a.api
    assert names(api.get("/api/clients?search=JOSHI")) == ["Joshi & Sons", "Meera Joshi"]
    assert names(api.get("/api/clients?search=bharatsteel")) == ["Bharat Steel"]
    assert names(api.get("/api/clients?search=99999 11")) == ["Meera Joshi"]


def test_search_treats_percent_and_underscore_literally(sample: Tenants) -> None:
    api = sample.a.api
    assert names(api.get("/api/clients?search=%25")) == [
        "100% Organic"
    ]  # a lone % is not "match all"
    assert api.get("/api/clients?search=_").json()["total"] == 0


def test_filter_by_type_and_assignee(sample: Tenants) -> None:
    api = sample.a.api
    assert names(api.get("/api/clients?client_type=company")) == ["Bharat Steel"]
    assert names(api.get(f"/api/clients?assigned_user_id={sample.a.staff.id}")) == ["Joshi & Sons"]


def test_sorting_and_stable_default_order(sample: Tenants) -> None:
    api = sample.a.api
    assert names(api.get("/api/clients"))[0] == "100% Organic"
    assert names(api.get("/api/clients?sort=name&order=desc"))[0] == "Meera Joshi"
    assert api.get("/api/clients?sort=password").status_code == 422  # sort columns are allow-listed


def test_pagination_reports_total_and_slices_correctly(
    tenants: Tenants, db_session: Session
) -> None:
    for i in range(30):
        make_client(db_session, tenants.a.firm, f"Client {i:02d}")
    api = tenants.a.api
    page1 = api.get("/api/clients?page_size=10&page=1").json()
    page3 = api.get("/api/clients?page_size=10&page=3").json()
    beyond = api.get("/api/clients?page_size=10&page=4").json()
    assert (page1["total"], len(page1["items"])) == (30, 10)
    assert [i["name"] for i in page3["items"]] == [f"Client {i:02d}" for i in range(20, 30)]
    assert beyond["items"] == [] and beyond["total"] == 30


@pytest.mark.parametrize("query", ["page_size=101", "page_size=0", "page=0", "status=weird"])
def test_invalid_list_parameters_are_rejected(tenants: Tenants, query: str) -> None:
    assert tenants.a.api.get(f"/api/clients?{query}").status_code == 422
