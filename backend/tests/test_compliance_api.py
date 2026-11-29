"""COMP-1: compliance types and schedule periods are firm-owned data, never hard-coded."""

import uuid
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, ComplianceSchedule, ComplianceType
from app.services.compliance import seed_demo, slugify
from tests.tenancy import AuthedClient, Tenants

SCHED = {
    "period_key": "2026-09",
    "label": "September 2026",
    "period_start": "2026-09-01",
    "period_end": "2026-09-30",
    "due_date": "2026-10-20",
    "source_note": "Example note, entered by the firm",
}


def new_type(api: AuthedClient, name: str = "Monthly Filing", **extra: object) -> dict[str, object]:
    r = api.post("/api/compliance-types", json={"name": name, "frequency": "monthly", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def new_schedule(api: AuthedClient, type_id: object, **over: object) -> dict[str, object]:
    r = api.post(f"/api/compliance-types/{type_id}/schedules", json={**SCHED, **over})
    assert r.status_code == 201, r.text
    return r.json()


def actions(db: Session) -> list[str]:
    return [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.created_at))]


# ---- types --------------------------------------------------------------------------------


def test_a_new_firm_has_no_compliance_types_and_nothing_is_seeded_automatically(
    tenants: Tenants,
) -> None:
    assert tenants.a.api.get("/api/compliance-types").json() == []


def test_admin_creates_a_type_and_the_code_is_derived_from_the_name(tenants: Tenants) -> None:
    body = new_type(tenants.a.api, "Monthly Filing (Example)")
    assert body["code"] == "monthly-filing-example"
    assert body["is_demo"] is False and body["is_active"] is True
    assert (body["schedule_count"], body["client_count"]) == (0, 0)


def test_staff_can_list_types_but_not_create_or_edit_them(tenants: Tenants) -> None:
    t = new_type(tenants.a.api)
    assert tenants.a.staff_api.get("/api/compliance-types").json()[0]["id"] == t["id"]
    payload = {"name": "X", "frequency": "annual"}
    assert tenants.a.staff_api.post("/api/compliance-types", json=payload).status_code == 403
    assert (
        tenants.a.staff_api.patch(
            f"/api/compliance-types/{t['id']}", json={"name": "Y"}
        ).status_code
        == 403
    )


def test_explicit_code_is_validated_and_duplicates_are_refused(tenants: Tenants) -> None:
    new_type(tenants.a.api, "One", code="my-code")
    api = tenants.a.api
    assert (
        api.post(
            "/api/compliance-types", json={"name": "Two", "frequency": "annual", "code": "my-code"}
        ).status_code
        == 409
    )
    assert (
        api.post(
            "/api/compliance-types",
            json={"name": "Same Name", "frequency": "annual", "code": "My Code!"},
        ).status_code
        == 422
    )
    new_type(api, "Monthly Filing")
    assert (
        api.post(
            "/api/compliance-types", json={"name": "monthly filing", "frequency": "annual"}
        ).status_code
        == 409
    )  # same slug


def test_the_same_code_may_exist_in_two_firms(tenants: Tenants) -> None:
    new_type(tenants.a.api, "Shared Name")
    assert new_type(tenants.b.api, "Shared Name")["code"] == "shared-name"


@pytest.mark.parametrize(
    "extra", [{"firm_id": str(uuid.uuid4())}, {"is_demo": True}, {"is_active": False}]
)
def test_tenant_and_demo_flags_cannot_be_set_by_the_client(
    tenants: Tenants, extra: dict[str, object]
) -> None:
    r = tenants.a.api.post(
        "/api/compliance-types", json={"name": "X", "frequency": "monthly", **extra}
    )
    assert r.status_code == 422


def test_update_changes_fields_but_never_the_code(tenants: Tenants) -> None:
    t = new_type(tenants.a.api)
    r = tenants.a.api.patch(
        f"/api/compliance-types/{t['id']}",
        json={"name": "Renamed", "frequency": "quarterly", "description": "d"},
    )
    assert (r.json()["name"], r.json()["frequency"], r.json()["code"]) == (
        "Renamed",
        "quarterly",
        t["code"],
    )
    assert (
        tenants.a.api.patch(
            f"/api/compliance-types/{t['id']}", json={"code": "new-code"}
        ).status_code
        == 422
    )
    assert (
        tenants.a.api.patch(f"/api/compliance-types/{t['id']}", json={"name": None}).status_code
        == 422
    )


def test_deactivated_types_are_hidden_by_default_and_recorded_in_the_audit_trail(
    tenants: Tenants, db_session: Session
) -> None:
    t = new_type(tenants.a.api)
    tenants.a.api.patch(f"/api/compliance-types/{t['id']}", json={"is_active": False})
    assert tenants.a.api.get("/api/compliance-types").json() == []
    assert len(tenants.a.api.get("/api/compliance-types?include_inactive=true").json()) == 1
    assert actions(db_session) == ["compliance_type.created", "compliance_type.deactivated"]


# ---- schedules (periods + due dates) ------------------------------------------------------


def test_schedules_are_listed_in_due_date_order_with_counts_on_the_type(tenants: Tenants) -> None:
    t = new_type(tenants.a.api)
    new_schedule(
        tenants.a.api,
        t["id"],
        period_key="2026-10",
        label="Oct",
        period_start="2026-10-01",
        period_end="2026-10-31",
        due_date="2026-11-20",
    )
    new_schedule(tenants.a.api, t["id"])
    listed = tenants.a.api.get(f"/api/compliance-types/{t['id']}/schedules").json()
    assert [s["period_key"] for s in listed] == ["2026-09", "2026-10"]
    assert listed[0]["due_date"] == "2026-10-20" and listed[0]["is_demo"] is False
    assert tenants.a.api.get("/api/compliance-types").json()[0]["schedule_count"] == 2


def test_only_admins_create_or_edit_schedules(tenants: Tenants) -> None:
    t = new_type(tenants.a.api)
    s = new_schedule(tenants.a.api, t["id"])
    assert (
        tenants.a.staff_api.post(
            f"/api/compliance-types/{t['id']}/schedules", json=SCHED
        ).status_code
        == 403
    )
    assert (
        tenants.a.staff_api.patch(
            f"/api/compliance-schedules/{s['id']}", json={"due_date": "2026-11-01"}
        ).status_code
        == 403
    )
    assert tenants.a.staff_api.get(f"/api/compliance-types/{t['id']}/schedules").status_code == 200


def test_a_period_can_only_exist_once_per_type(tenants: Tenants) -> None:
    t = new_type(tenants.a.api)
    new_schedule(tenants.a.api, t["id"])
    r = tenants.a.api.post(f"/api/compliance-types/{t['id']}/schedules", json=SCHED)
    assert r.status_code == 409 and "already exists" in r.json()["detail"]
    assert len(tenants.a.api.get(f"/api/compliance-types/{t['id']}/schedules").json()) == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"period_end": "2026-08-31"},  # ends before it starts
        {"due_date": "1999-12-31"},
        {"due_date": "2101-01-01"},
        {"due_date": "20-10-2026"},  # not ISO
        {"period_key": "bad/key"},
        {"label": "   "},
        {"is_demo": True},
        {"firm_id": str(uuid.uuid4())},
    ],
)
def test_invalid_schedules_are_rejected(tenants: Tenants, bad: dict[str, object]) -> None:
    t = new_type(tenants.a.api)
    assert (
        tenants.a.api.post(
            f"/api/compliance-types/{t['id']}/schedules", json={**SCHED, **bad}
        ).status_code
        == 422
    )


def test_cannot_add_periods_to_an_inactive_type(tenants: Tenants) -> None:
    t = new_type(tenants.a.api)
    tenants.a.api.patch(f"/api/compliance-types/{t['id']}", json={"is_active": False})
    assert (
        tenants.a.api.post(f"/api/compliance-types/{t['id']}/schedules", json=SCHED).status_code
        == 409
    )


def test_changing_a_due_date_is_audited_with_before_and_after_and_a_noop_is_not(
    tenants: Tenants, db_session: Session
) -> None:
    t = new_type(tenants.a.api)
    s = new_schedule(tenants.a.api, t["id"])
    r = tenants.a.api.patch(
        f"/api/compliance-schedules/{s['id']}",
        json={"due_date": "2026-10-25", "source_note": "Extended by notice"},
    )
    assert r.json()["due_date"] == "2026-10-25"
    tenants.a.api.patch(
        f"/api/compliance-schedules/{s['id']}", json={"due_date": "2026-10-25"}
    )  # no change
    entries = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "compliance_schedule.updated")
    ).all()
    assert len(entries) == 1
    changes = entries[0].details["changes"]
    assert changes["due_date"] == {"from": "2026-10-20", "to": "2026-10-25"}
    assert (
        entries[0].details["period_key"] == "2026-09"
        and entries[0].actor_user_id == tenants.a.admin.id
    )


def test_period_key_is_immutable_and_period_order_is_checked_on_partial_updates(
    tenants: Tenants,
) -> None:
    t = new_type(tenants.a.api)
    s = new_schedule(tenants.a.api, t["id"])
    api = tenants.a.api
    assert (
        api.patch(f"/api/compliance-schedules/{s['id']}", json={"period_key": "other"}).status_code
        == 422
    )
    assert (
        api.patch(
            f"/api/compliance-schedules/{s['id']}", json={"period_start": "2026-10-15"}
        ).status_code
        == 422
    )  # after existing end
    assert (
        api.patch(f"/api/compliance-schedules/{s['id']}", json={"label": None}).status_code == 422
    )


def test_bulk_create_is_all_or_nothing(tenants: Tenants) -> None:
    t = new_type(tenants.a.api)
    new_schedule(
        tenants.a.api,
        t["id"],
        period_key="2026-10",
        label="Oct",
        period_start="2026-10-01",
        period_end="2026-10-31",
        due_date="2026-11-20",
    )
    months = [
        {
            **SCHED,
            "period_key": f"2027-{m:02d}",
            "label": f"M{m}",
            "period_start": f"2027-{m:02d}-01",
            "period_end": f"2027-{m:02d}-28",
            "due_date": f"2027-{m:02d}-28",
        }
        for m in range(1, 4)
    ]
    clash = [*months, {**SCHED, "period_key": "2026-10"}]
    r = tenants.a.api.post(
        f"/api/compliance-types/{t['id']}/schedules/bulk", json={"schedules": clash}
    )
    assert r.status_code == 409 and "2026-10" in r.json()["detail"]
    assert (
        len(tenants.a.api.get(f"/api/compliance-types/{t['id']}/schedules").json()) == 1
    )  # nothing was created

    repeated = tenants.a.api.post(
        f"/api/compliance-types/{t['id']}/schedules/bulk",
        json={"schedules": [months[0], months[0]]},
    )
    assert repeated.status_code == 409

    ok = tenants.a.api.post(
        f"/api/compliance-types/{t['id']}/schedules/bulk", json={"schedules": months}
    )
    assert ok.status_code == 201 and len(ok.json()) == 3
    assert (
        tenants.a.api.post(
            f"/api/compliance-types/{t['id']}/schedules/bulk", json={"schedules": []}
        ).status_code
        == 422
    )
    too_many = [{**SCHED, "period_key": f"k{i}"} for i in range(61)]
    assert (
        tenants.a.api.post(
            f"/api/compliance-types/{t['id']}/schedules/bulk", json={"schedules": too_many}
        ).status_code
        == 422
    )


# ---- tenant isolation ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", "/api/compliance-types/{id}", {"name": "Hijack"}),
        ("GET", "/api/compliance-types/{id}/schedules", None),
        ("POST", "/api/compliance-types/{id}/schedules", SCHED),
        ("POST", "/api/compliance-types/{id}/schedules/bulk", {"schedules": [SCHED]}),
        ("POST", "/api/compliance-types/{id}/applicability", {"all_active": True}),
    ],
)
def test_other_firms_type_looks_exactly_like_a_missing_type(
    tenants: Tenants, method: str, path: str, body: dict[str, object] | None
) -> None:
    t = new_type(tenants.a.api)
    kw = {"json": body} if body is not None else {}
    cross = tenants.b.api.request(method, path.format(id=t["id"]), **kw)
    missing = tenants.b.api.request(method, path.format(id=uuid.uuid4()), **kw)
    assert cross.status_code == 404
    assert (cross.status_code, cross.json()) == (missing.status_code, missing.json())


def test_other_firms_schedule_cannot_be_read_or_changed(
    tenants: Tenants, db_session: Session
) -> None:
    t = new_type(tenants.a.api)
    s = new_schedule(tenants.a.api, t["id"])
    r = tenants.b.api.patch(f"/api/compliance-schedules/{s['id']}", json={"due_date": "2026-12-31"})
    assert r.status_code == 404
    assert db_session.get(ComplianceSchedule, s["id"]).due_date == date(2026, 10, 20)  # type: ignore[union-attr]


def test_each_firm_sees_only_its_own_types(tenants: Tenants) -> None:
    new_type(tenants.a.api, "Only A")
    new_type(tenants.b.api, "Only B")
    assert [t["name"] for t in tenants.a.api.get("/api/compliance-types").json()] == ["Only A"]
    assert [t["name"] for t in tenants.b.api.get("/api/compliance-types").json()] == ["Only B"]


# ---- demo data (COMP-5) -------------------------------------------------------------------


def test_demo_seed_creates_clearly_flagged_sample_data_and_is_idempotent(
    tenants: Tenants, db_session: Session
) -> None:
    assert seed_demo(db_session, tenants.a.firm.id, tenants.a.admin.id, date(2026, 10, 30)) == 3
    assert seed_demo(db_session, tenants.a.firm.id, tenants.a.admin.id, date(2026, 10, 30)) == 0

    listed = tenants.a.api.get("/api/compliance-types").json()
    assert {t["code"] for t in listed} == {"demo-monthly", "demo-quarterly", "demo-annual"}
    assert all(t["is_demo"] and t["name"].startswith("DEMO") for t in listed)

    by_code = {t["code"]: t["id"] for t in listed}
    monthly = tenants.a.api.get(f"/api/compliance-types/{by_code['demo-monthly']}/schedules").json()
    assert [s["period_key"] for s in monthly] == ["2026-09", "2026-10", "2026-11", "2026-12"]
    assert all(
        s["is_demo"] and s["label"].startswith("DEMO") and "DEMO DATA" in s["source_note"]
        for s in monthly
    )
    quarterly = tenants.a.api.get(
        f"/api/compliance-types/{by_code['demo-quarterly']}/schedules"
    ).json()
    assert [s["period_key"] for s in quarterly] == ["2026-Q4", "2027-Q1"]
    assert all(
        date.fromisoformat(s["due_date"]) > date.fromisoformat(s["period_end"])
        for s in monthly + quarterly
    )
    assert tenants.b.api.get("/api/compliance-types").json() == []  # nothing leaks to another firm


def test_slugify_always_produces_a_valid_code() -> None:
    import re

    pattern = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
    for name in [
        "Monthly Filing (Example)",
        "!!!",
        "A",
        "x" * 100,
        "  Spaces  and--dashes  ",
        "Ünïcode नाम",
    ]:
        assert pattern.match(slugify(name)), name
    assert slugify("Monthly Filing (Example)") == "monthly-filing-example"


# ---- database-level guarantees ------------------------------------------------------------


def test_database_refuses_a_schedule_pointing_at_another_firms_type(
    tenants: Tenants, db_session: Session
) -> None:
    from sqlalchemy.exc import IntegrityError

    foreign = ComplianceType(firm_id=tenants.b.firm.id, code="b-type", name="B", frequency="annual")
    db_session.add(foreign)
    db_session.flush()
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            ComplianceSchedule(
                firm_id=tenants.a.firm.id,
                compliance_type_id=foreign.id,
                period_key="k",
                label="L",
                period_start=date(2026, 1, 1),
                period_end=date(2026, 1, 31),
                due_date=date(2026, 2, 10),
            )
        )
        db_session.flush()


@pytest.mark.parametrize(
    "bad",
    [
        {"code": "Bad Code"},
        {"code": "x"},
        {"frequency": "weekly"},
        {"name": "   "},
    ],
)
def test_database_checks_on_compliance_types(
    tenants: Tenants, db_session: Session, bad: dict[str, str]
) -> None:
    from sqlalchemy.exc import IntegrityError

    fields = {"code": "ok-code", "name": "Ok", "frequency": "annual", **bad}
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(ComplianceType(firm_id=tenants.a.firm.id, **fields))
        db_session.flush()


@pytest.mark.parametrize(
    "bad",
    [
        {"period_end": date(2025, 12, 31)},
        {"due_date": date(1999, 1, 1)},
        {"due_date": date(2101, 1, 1)},
        {"label": ""},
    ],
)
def test_database_checks_on_schedules_hold_even_if_the_api_were_bypassed(
    tenants: Tenants, db_session: Session, bad: dict[str, object]
) -> None:
    from sqlalchemy.exc import IntegrityError

    ctype = ComplianceType(firm_id=tenants.a.firm.id, code="ok-code", name="Ok", frequency="annual")
    db_session.add(ctype)
    db_session.flush()
    fields: dict[str, object] = {
        "period_key": "k",
        "label": "L",
        "period_start": date(2026, 1, 1),
        "period_end": date(2026, 1, 31),
        "due_date": date(2026, 2, 10),
        **bad,
    }
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(
            ComplianceSchedule(firm_id=tenants.a.firm.id, compliance_type_id=ctype.id, **fields)
        )
        db_session.flush()


# ---- blank optional text is stored as NULL ------------------------------------------------


def test_blank_source_notes_and_descriptions_are_stored_as_null(tenants: Tenants) -> None:
    t = new_type(tenants.a.api, "Blankable", description="   ")
    assert t["description"] is None
    s = new_schedule(tenants.a.api, t["id"], source_note="   ")
    assert s["source_note"] is None
    with_note = new_schedule(
        tenants.a.api, t["id"], period_key="2026-10", source_note="Per notice 1"
    )
    assert with_note["source_note"] == "Per notice 1"
    cleared = tenants.a.api.patch(
        f"/api/compliance-schedules/{with_note['id']}", json={"source_note": ""}
    )
    assert cleared.status_code == 200 and cleared.json()["source_note"] is None
    cleared_desc = tenants.a.api.patch(f"/api/compliance-types/{t['id']}", json={"description": ""})
    assert cleared_desc.json()["description"] is None


def test_an_empty_code_falls_back_to_the_name_derived_code(tenants: Tenants) -> None:
    r = tenants.a.api.post(
        "/api/compliance-types", json={"name": "Auto Coded", "frequency": "annual", "code": ""}
    )
    assert r.status_code == 201 and r.json()["code"] == "auto-coded"
