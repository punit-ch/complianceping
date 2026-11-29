"""CLI-4: CSV import. Dry run first, all-or-nothing, duplicates reported, nothing lost silently."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, Client
from tests.factories import make_client
from tests.tenancy import Tenants

HEADER = "Name,Type,Email,Phone,Notes,Assigned To\n"
GOOD = HEADER + (
    "Sharma Textiles,Proprietorship,owner@sharma.example.com,+91 98765 43210,GST monthly,\n"
    "Joshi & Sons,partnership,,,,\n"
    "Bharat Steel Pvt Ltd,Pvt Ltd,accounts@bharat.example.com,,,\n"
)


def post(tenant_api, csv_text: str, dry_run: bool | None = None):  # type: ignore[no-untyped-def]
    body: dict[str, object] = {"csv_text": csv_text}
    if dry_run is not None:
        body["dry_run"] = dry_run
    return tenant_api.post("/api/clients/import", json=body)


def count(db: Session, firm_id) -> int:  # type: ignore[no-untyped-def]
    return db.scalar(select(func.count()).select_from(Client).where(Client.firm_id == firm_id)) or 0


# ---- dry run vs commit --------------------------------------------------------------------


def test_dry_run_is_the_default_and_writes_nothing(tenants: Tenants, db_session: Session) -> None:
    response = post(tenants.a.api, GOOD)  # no dry_run flag at all
    body = response.json()
    assert response.status_code == 200
    assert body["dry_run"] is True and body["committed"] is False
    assert (body["total_rows"], body["importable_rows"], body["error_rows"], body["imported"]) == (
        3,
        3,
        0,
        0,
    )
    assert count(db_session, tenants.a.firm.id) == 0


def test_commit_imports_the_rows_into_the_callers_firm_with_normalised_values(
    tenants: Tenants, db_session: Session
) -> None:
    body = post(tenants.a.api, GOOD, dry_run=False).json()
    assert body["committed"] is True and body["imported"] == 3
    rows = {
        c.name: c
        for c in db_session.scalars(select(Client).where(Client.firm_id == tenants.a.firm.id))
    }
    assert rows["Bharat Steel Pvt Ltd"].client_type == "company"  # "Pvt Ltd" understood
    assert rows["Sharma Textiles"].client_type == "proprietorship"  # case-insensitive
    assert rows["Sharma Textiles"].notes == "GST monthly"
    assert rows["Joshi & Sons"].email is None
    assert count(db_session, tenants.b.firm.id) == 0
    audit = db_session.scalars(select(AuditLog).where(AuditLog.action == "clients.imported")).one()
    assert audit.details["imported"] == 3 and "sharma" not in str(audit.details).lower()


def test_staff_can_import_too(tenants: Tenants) -> None:
    assert post(tenants.a.staff_api, GOOD, dry_run=False).json()["imported"] == 3


# ---- all-or-nothing on errors -------------------------------------------------------------


BAD = HEADER + (
    "Good Client,llp,good@example.com,,,\n"  # row 2 ok
    ",llp,noname@example.com,,,\n"  # row 3: no name
    "Bad Email Co,llp,not-an-email,,,\n"  # row 4
    "Bad Type Co,spaceship,,,,\n"  # row 5
    "Bad Phone Co,llp,,call me,,\n"  # row 6
    "Ghost Assignee,llp,,,,nobody@example.com\n"  # row 7
)


def test_one_bad_row_blocks_the_whole_commit_and_nothing_is_imported(
    tenants: Tenants, db_session: Session
) -> None:
    body = post(tenants.a.api, BAD, dry_run=False).json()
    assert body["committed"] is False and body["imported"] == 0
    assert body["error_rows"] == 5 and body["importable_rows"] == 1
    assert count(db_session, tenants.a.firm.id) == 0  # even the good row was not imported


def test_errors_carry_the_spreadsheet_row_number_column_and_a_helpful_message(
    tenants: Tenants,
) -> None:
    issues = {
        (i["row"], i["column"]): i["message"] for i in post(tenants.a.api, BAD).json()["issues"]
    }
    assert issues[(3, "Name")] == "Name is required."
    assert "valid email" in issues[(4, "Email")]
    assert "Unknown client type" in issues[(5, "Type")] and "proprietorship" in issues[(5, "Type")]
    assert "Phone may contain" in issues[(6, "Phone")]
    assert "nobody@example.com" in issues[(7, "Assigned To")]
    assert all(row in {3, 4, 5, 6, 7} for row, _ in issues)  # the good row 2 is not flagged


def test_blank_lines_are_skipped_but_row_numbers_still_match_the_spreadsheet(
    tenants: Tenants,
) -> None:
    csv_text = HEADER + "A Co,llp,,,,\n\n\nB Co,spaceship,,,,\n"
    issue = post(tenants.a.api, csv_text).json()["issues"][0]
    assert issue["row"] == 5  # header=1, A Co=2, two blank rows=3,4, B Co=5


def test_extra_values_beyond_the_header_are_an_error_not_silently_dropped(tenants: Tenants) -> None:
    body = post(tenants.a.api, HEADER + "A Co,llp,,,,,surprise\n").json()
    assert body["error_rows"] == 1 and "more values" in body["issues"][0]["message"]


def test_missing_type_is_reported_per_row(tenants: Tenants) -> None:
    body = post(tenants.a.api, "Name,Type\nNo Type Co,\n").json()
    assert body["issues"][0]["message"] == "Client type is required."


# ---- duplicates ---------------------------------------------------------------------------


def test_duplicates_of_existing_clients_are_reported_and_skipped_not_merged(
    tenants: Tenants, db_session: Session
) -> None:
    make_client(db_session, tenants.a.firm, "Existing Sharma", email="owner@sharma.example.com")
    body = post(tenants.a.api, GOOD, dry_run=False).json()
    assert body["duplicate_rows"] == 1 and body["imported"] == 2 and body["committed"] is True
    dup = next(i for i in body["issues"] if i["kind"] == "duplicate")
    assert dup["row"] == 2 and "already exists" in dup["message"]
    existing = db_session.scalars(
        select(Client).where(Client.email == "owner@sharma.example.com")
    ).all()
    assert [c.name for c in existing] == ["Existing Sharma"]  # untouched, not overwritten


def test_archived_clients_count_as_existing_for_duplicate_detection(
    tenants: Tenants, db_session: Session
) -> None:
    from app.core.clock import utcnow

    make_client(
        db_session, tenants.a.firm, "Old", email="owner@sharma.example.com", archived_at=utcnow()
    )
    assert post(tenants.a.api, GOOD).json()["duplicate_rows"] == 1


def test_the_same_email_twice_in_one_file_imports_only_the_first(
    tenants: Tenants, db_session: Session
) -> None:
    csv_text = HEADER + "First,llp,Same@Example.com,,,\nSecond,llp,same@example.com,,,\n"
    body = post(tenants.a.api, csv_text, dry_run=False).json()
    assert (body["imported"], body["duplicate_rows"]) == (1, 1)
    assert body["issues"][0]["row"] == 3 and "earlier in this file" in body["issues"][0]["message"]


def test_rows_without_email_are_never_treated_as_duplicates(tenants: Tenants) -> None:
    body = post(tenants.a.api, HEADER + "Sharma,llp,,,,\nSharma,llp,,,,\n", dry_run=False).json()
    assert body["imported"] == 2 and body["duplicate_rows"] == 0


# ---- file-level handling ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("csv_text", "message"),
    [
        ("   \n", "empty"),
        ("Name,Type\n", "no client rows"),
        ("Email,Phone\na@b.co,123456\n", "Missing required column"),
        ("Name,Name,Type\nA,B,llp\n", "duplicates"),
    ],
)
def test_unusable_files_are_rejected_with_a_clear_message(
    tenants: Tenants, csv_text: str, message: str
) -> None:
    response = post(tenants.a.api, csv_text)
    assert response.status_code == 422
    assert message in response.json()["detail"]


def test_header_aliases_bom_and_alternative_delimiters_are_understood(tenants: Tenants) -> None:
    for text in (
        "\ufeffClient Name;Entity Type;E-mail;Mobile No\n"  # BOM + semicolons
        "A Co;LLP;a@example.com;99999 11111\n",
        "client name\tcategory\temail id\tcontact\nA Co\tllp\ta@example.com\t99999 11111\n",  # tabs
        "NAME,type,Email,PHONE\nA Co,Llp,a@example.com,99999 11111\n",  # odd casing
    ):
        body = post(tenants.a.api, text).json()
        assert (body["total_rows"], body["importable_rows"], body["error_rows"]) == (1, 1, 0), text


def test_columns_we_do_not_store_are_ignored_but_reported(
    tenants: Tenants, db_session: Session
) -> None:
    csv_text = "Name,Type,PAN,GSTIN\nSharma,llp,ABCDE1234F,27ABCDE1234F1Z5\n"
    body = post(tenants.a.api, csv_text, dry_run=False).json()
    assert body["imported"] == 1
    assert "PAN" in body["warnings"][0] and "GSTIN" in body["warnings"][0]
    client = db_session.scalars(select(Client)).one()
    assert (
        "ABCDE1234F" not in f"{client.name}{client.notes}{client.email}{client.phone}"
    )  # really not stored


def test_a_file_that_is_not_utf8_gets_a_warning(tenants: Tenants) -> None:
    body = post(tenants.a.api, HEADER + "Caf\ufffd Co,llp,,,,\n").json()
    assert any("UTF-8" in w for w in body["warnings"])


def test_assignment_by_email_works_case_insensitively(
    tenants: Tenants, db_session: Session
) -> None:
    csv_text = HEADER + "A Co,llp,,,,STAFF-A@example.test\n"
    post(tenants.a.api, csv_text, dry_run=False)
    assert db_session.scalars(select(Client)).one().assigned_user_id == tenants.a.staff.id


def test_cannot_assign_to_inactive_users_or_users_of_another_firm(
    tenants: Tenants, db_session: Session
) -> None:
    tenants.a.staff.is_active = False
    db_session.flush()
    for assignee in ("staff-a@example.test", "staff-b@example.test"):
        body = post(tenants.a.api, HEADER + f"A Co,llp,,,,{assignee}\n").json()
        assert body["error_rows"] == 1, assignee


def test_row_limit_and_oversize_bodies_are_refused(tenants: Tenants) -> None:
    many = "Name,Type\n" + "A,llp\n" * 5001
    assert post(tenants.a.api, many).status_code == 422
    assert post(tenants.a.api, "x" * 2_500_001).status_code == 422  # beyond the field limit


def test_reported_issues_are_capped_but_counts_stay_exact(tenants: Tenants) -> None:
    body = post(tenants.a.api, "Name,Type\n" + "Bad,spaceship\n" * 300).json()
    assert (
        body["error_rows"] == 300
        and len(body["issues"]) == 200
        and body["issues_truncated"] is True
    )


# ---- tenant isolation and auth ------------------------------------------------------------


def test_another_firms_clients_are_not_duplicates_and_data_lands_in_the_right_firm(
    tenants: Tenants, db_session: Session
) -> None:
    make_client(db_session, tenants.b.firm, "Firm B Sharma", email="owner@sharma.example.com")
    body = post(tenants.a.api, GOOD, dry_run=False).json()
    assert body["duplicate_rows"] == 0 and body["imported"] == 3  # B's email does not block A
    assert count(db_session, tenants.a.firm.id) == 3
    assert count(db_session, tenants.b.firm.id) == 1  # B untouched


def test_import_requires_login_csrf_and_rejects_a_client_supplied_firm(tenants: Tenants) -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    anon = TestClient(app)
    assert anon.post("/api/clients/import", json={"csv_text": GOOD}).status_code == 401
    bad = tenants.a.api.post(
        "/api/clients/import", json={"csv_text": GOOD, "firm_id": str(tenants.b.firm.id)}
    )
    assert bad.status_code == 422


def test_overlong_values_get_a_plain_message(tenants: Tenants) -> None:
    body = post(tenants.a.api, "Name,Type\n" + "N" * 201 + ",llp\n").json()
    assert body["issues"][0]["message"] == "Too long (maximum 200 characters)."


def test_template_downloads_as_csv_and_is_itself_a_valid_import(tenants: Tenants) -> None:
    response = tenants.a.api.get("/api/clients/import/template")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    body = post(tenants.a.api, response.text).json()  # the BOM + example rows must import cleanly
    assert (body["error_rows"], body["importable_rows"]) == (0, 2)


def test_template_requires_login() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    assert TestClient(app).get("/api/clients/import/template").status_code == 401
