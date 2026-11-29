"""Deleting a period, removing demo data, and firm settings."""

from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AuditLog,
    ClientComplianceType,
    ComplianceSchedule,
    ComplianceTask,
    ComplianceType,
)
from app.services.compliance import seed_demo
from tests.factories import make_client
from tests.tenancy import Tenants

SCHED = {
    "period_key": "2026-09",
    "label": "September 2026",
    "period_start": "2026-09-01",
    "period_end": "2026-09-30",
    "due_date": "2026-10-20",
    "source_note": "test",
}


def count(db: Session, model: type, firm_id: object) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.firm_id == firm_id)) or 0  # type: ignore[attr-defined]


def real_type_with_tasks(t: Tenants, db: Session) -> tuple[dict, dict]:  # type: ignore[type-arg]
    """A real (non-demo) type with one period and tasks for two clients."""
    make_client(db, t.a.firm, "Alpha", "company")
    make_client(db, t.a.firm, "Beta", "company")
    ctype = t.a.api.post(
        "/api/compliance-types", json={"name": "Real Filing", "frequency": "monthly"}
    ).json()
    sched = t.a.api.post(f"/api/compliance-types/{ctype['id']}/schedules", json=SCHED).json()
    t.a.api.post(f"/api/compliance-types/{ctype['id']}/applicability", json={"all_active": True})
    t.a.api.post(f"/api/compliance-schedules/{sched['id']}/generate-tasks")
    return ctype, sched


# ---- deleting a period --------------------------------------------------------------------


def test_a_period_without_tasks_can_be_deleted_and_the_deletion_is_audited(
    tenants: Tenants, db_session: Session
) -> None:
    ctype = tenants.a.api.post(
        "/api/compliance-types", json={"name": "Tee", "frequency": "monthly"}
    ).json()
    sched = tenants.a.api.post(f"/api/compliance-types/{ctype['id']}/schedules", json=SCHED).json()
    assert (
        tenants.a.api.request("DELETE", f"/api/compliance-schedules/{sched['id']}").status_code
        == 204
    )
    assert tenants.a.api.get(f"/api/compliance-types/{ctype['id']}/schedules").json() == []
    assert tenants.a.api.get("/api/compliance-types").json()[0]["schedule_count"] == 0
    entry = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "compliance_schedule.deleted")
    ).one()
    assert entry.details == {"type_code": "tee", "period_key": "2026-09", "due_date": "2026-10-20"}
    assert (
        tenants.a.api.request("DELETE", f"/api/compliance-schedules/{sched['id']}").status_code
        == 404
    )  # already gone


def test_a_period_with_tasks_cannot_be_deleted_and_nothing_changes(
    tenants: Tenants, db_session: Session
) -> None:
    _, sched = real_type_with_tasks(tenants, db_session)
    r = tenants.a.api.request("DELETE", f"/api/compliance-schedules/{sched['id']}")
    assert r.status_code == 409 and "2 tasks exist" in r.json()["detail"]
    assert count(db_session, ComplianceTask, tenants.a.firm.id) == 2
    assert db_session.get(ComplianceSchedule, sched["id"]) is not None


def test_deleting_a_period_is_admin_only_and_firm_scoped(tenants: Tenants) -> None:
    ctype = tenants.a.api.post(
        "/api/compliance-types", json={"name": "Tee", "frequency": "monthly"}
    ).json()
    sched = tenants.a.api.post(f"/api/compliance-types/{ctype['id']}/schedules", json=SCHED).json()
    assert (
        tenants.a.staff_api.request(
            "DELETE", f"/api/compliance-schedules/{sched['id']}"
        ).status_code
        == 403
    )
    assert (
        tenants.b.api.request("DELETE", f"/api/compliance-schedules/{sched['id']}").status_code
        == 404
    )
    assert len(tenants.a.api.get(f"/api/compliance-types/{ctype['id']}/schedules").json()) == 1


# ---- demo data removal --------------------------------------------------------------------


def seeded(t: Tenants, db: Session) -> dict:  # type: ignore[type-arg]
    seed_demo(db, t.a.firm.id, t.a.admin.id, date(2026, 10, 30))
    seed_demo(db, t.b.firm.id, t.b.admin.id, date(2026, 10, 30))
    types = {x["code"]: x for x in t.a.api.get("/api/compliance-types").json()}
    t.a.api.post(
        f"/api/compliance-types/{types['demo-monthly']['id']}/applicability",
        json={"all_active": True},
    )
    first = t.a.api.get(f"/api/compliance-types/{types['demo-monthly']['id']}/schedules").json()[0]
    t.a.api.post(f"/api/compliance-schedules/{first['id']}/generate-tasks")
    return types


def test_purge_removes_exactly_the_demo_data_and_nothing_else(
    tenants: Tenants, db_session: Session
) -> None:
    real, real_sched = real_type_with_tasks(tenants, db_session)
    seeded(tenants, db_session)
    firm = tenants.a.firm.id

    r = tenants.a.api.post("/api/compliance/demo/purge")
    assert r.status_code == 200
    body = r.json()
    assert (body["types"], body["schedules"]) == (
        3,
        8,
    )  # 4 monthly + 2 quarterly + 2 annual periods
    assert body["tasks"] > 0 and body["applicability_rows"] > 0

    remaining = {
        t["code"] for t in tenants.a.api.get("/api/compliance-types?include_inactive=true").json()
    }
    assert remaining == {real["code"]}  # the real type survived
    assert count(db_session, ComplianceSchedule, firm) == 1 and db_session.get(
        ComplianceSchedule, real_sched["id"]
    )
    assert count(db_session, ComplianceTask, firm) == 2  # the real tasks survived
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(ClientComplianceType)
            .where(
                ClientComplianceType.firm_id == firm,
                ClientComplianceType.compliance_type_id != real["id"],
            )
        )
        == 0
    )


def test_purge_never_touches_another_firms_demo_data(tenants: Tenants, db_session: Session) -> None:
    seeded(tenants, db_session)
    tenants.a.api.post("/api/compliance/demo/purge")
    assert [t["code"] for t in tenants.b.api.get("/api/compliance-types").json()].count(
        "demo-monthly"
    ) == 1
    assert count(db_session, ComplianceType, tenants.b.firm.id) == 3


def test_purge_is_admin_only_audited_and_idempotent(tenants: Tenants, db_session: Session) -> None:
    seeded(tenants, db_session)
    assert tenants.a.staff_api.post("/api/compliance/demo/purge").status_code == 403
    first = tenants.a.api.post("/api/compliance/demo/purge").json()
    again = tenants.a.api.post("/api/compliance/demo/purge").json()
    assert again == {"types": 0, "schedules": 0, "tasks": 0, "applicability_rows": 0}
    entries = db_session.scalars(
        select(AuditLog)
        .where(AuditLog.action == "compliance.demo_purged")
        .order_by(AuditLog.created_at)
    ).all()
    assert entries[0].details == first and entries[0].actor_user_id == tenants.a.admin.id


def test_purge_refuses_rather_than_deleting_real_periods_added_to_a_demo_type(
    tenants: Tenants, db_session: Session
) -> None:
    make_client(db_session, tenants.a.firm, "Alpha", "company")
    types = seeded(tenants, db_session)
    tenants.a.api.post(
        f"/api/compliance-types/{types['demo-annual']['id']}/schedules",
        json={**SCHED, "period_key": "REAL-1"},
    )
    r = tenants.a.api.post("/api/compliance/demo/purge")
    assert r.status_code == 409 and "not demo data" in r.json()["detail"]
    assert count(db_session, ComplianceType, tenants.a.firm.id) == 3  # nothing was deleted
    assert count(db_session, ComplianceTask, tenants.a.firm.id) > 0


# ---- firm settings ------------------------------------------------------------------------


def test_everyone_can_read_firm_settings_and_the_defaults_are_sensible(tenants: Tenants) -> None:
    for api in (tenants.a.api, tenants.a.staff_api):
        assert api.get("/api/firm/settings").json() == {
            "name": "Firm A",
            "timezone": "Asia/Kolkata",
            "due_soon_days": 7,
        }


def test_admin_updates_settings_and_it_is_audited_only_when_something_changed(
    tenants: Tenants, db_session: Session
) -> None:
    r = tenants.a.api.patch(
        "/api/firm/settings", json={"due_soon_days": 14, "timezone": "Asia/Dubai"}
    )
    assert r.json() == {"name": "Firm A", "timezone": "Asia/Dubai", "due_soon_days": 14}
    tenants.a.api.patch("/api/firm/settings", json={"due_soon_days": 14})  # no change
    entries = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "firm.settings_updated")
    ).all()
    assert len(entries) == 1
    assert entries[0].details["changes"] == {
        "due_soon_days": {"from": 7, "to": 14},
        "timezone": {"from": "Asia/Kolkata", "to": "Asia/Dubai"},
    }


@pytest.mark.parametrize(
    "body",
    [
        {"due_soon_days": 0},
        {"due_soon_days": 91},
        {"due_soon_days": "soon"},
        {"due_soon_days": None},
        {"timezone": "Mars/Base"},
        {"timezone": None},
        {"name": "Renamed"},
        {"firm_id": "x"},
        {"is_active": False},
    ],
)
def test_invalid_settings_are_refused_and_change_nothing(
    tenants: Tenants, body: dict[str, object]
) -> None:
    assert tenants.a.api.patch("/api/firm/settings", json=body).status_code == 422
    assert tenants.a.api.get("/api/firm/settings").json()["due_soon_days"] == 7


def test_staff_cannot_change_settings_and_firms_are_independent(tenants: Tenants) -> None:
    assert (
        tenants.a.staff_api.patch("/api/firm/settings", json={"due_soon_days": 3}).status_code
        == 403
    )
    tenants.a.api.patch("/api/firm/settings", json={"due_soon_days": 30})
    assert tenants.b.api.get("/api/firm/settings").json()["due_soon_days"] == 7
