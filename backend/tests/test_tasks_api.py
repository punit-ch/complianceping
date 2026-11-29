"""COMP-2, COMP-3, COMP-4: generating tasks, derived statuses, completion and due-date overrides."""

import uuid
from datetime import UTC, datetime
from urllib.parse import urlencode

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, ComplianceTask
from tests.factories import make_client
from tests.tenancy import AuthedClient, Tenants

# 11:30 on 10 Nov 2026 in Kolkata, so the firm's "today" is 2026-11-10 and the window is 7 days.
FROZEN = datetime(2026, 11, 10, 6, 0, tzinfo=UTC)

# (period key, due date, expected status on the frozen day with a 7-day window)
PERIODS = [
    ("2026-10", "2026-11-05", "overdue"),
    ("2026-11", "2026-11-10", "due_soon"),  # due today
    ("2026-12", "2026-11-17", "due_soon"),  # exactly today + 7
    ("2027-01", "2026-11-18", "upcoming"),  # one day beyond
]


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.tasks.utcnow", lambda: FROZEN)


def listing(api: AuthedClient, **params: object) -> dict:  # type: ignore[type-arg]
    query = urlencode({k: v for k, v in params.items() if v is not None})
    r = api.get(f"/api/compliance-tasks?page_size=100&{query}")
    assert r.status_code == 200, r.text
    return r.json()


def summary(api: AuthedClient, **params: object) -> dict:  # type: ignore[type-arg]
    r = api.get(f"/api/compliance-tasks/summary?{urlencode(params)}")
    assert r.status_code == 200, r.text
    return r.json()


class World:
    """Firm A: one type applied to Alpha and Beta; Delta is archived, Gamma never gets the type."""

    def __init__(self, tenants: Tenants, db: Session) -> None:
        self.t, self.db, self.api = tenants, db, tenants.a.api
        self.type = self.api.post(
            "/api/compliance-types", json={"name": "Monthly", "frequency": "monthly"}
        ).json()
        firm = tenants.a.firm
        self.alpha = make_client(
            db, firm, "Alpha Pvt Ltd", "company", assigned_user_id=tenants.a.staff.id
        )
        self.beta = make_client(db, firm, "Beta LLP", "llp")
        self.gamma = make_client(db, firm, "Gamma", "individual")  # never gets the type
        self.delta = make_client(db, firm, "Delta Co", "company")
        self.api.post(
            f"/api/compliance-types/{self.type['id']}/applicability",
            json={"client_types": ["company", "llp"]},
        )
        from app.core.clock import utcnow

        self.delta.archived_at = utcnow()  # archived AFTER the type was applied to it
        db.flush()
        self.schedules: dict[str, dict] = {}  # type: ignore[type-arg]
        for key, due, _ in PERIODS:
            r = self.api.post(
                f"/api/compliance-types/{self.type['id']}/schedules",
                json={
                    "period_key": key,
                    "label": f"Period {key}",
                    "period_start": "2026-01-01",
                    "period_end": "2026-01-31",
                    "due_date": due,
                    "source_note": "test",
                },
            )
            assert r.status_code == 201, r.text
            self.schedules[key] = r.json()

    def generate(self, key: str | None = None) -> None:
        for k in [key] if key else list(self.schedules):
            assert (
                self.api.post(
                    f"/api/compliance-schedules/{self.schedules[k]['id']}/generate-tasks"
                ).status_code
                == 200
            )

    def task(self, client_name: str, period: str, api: AuthedClient | None = None) -> dict:  # type: ignore[type-arg]
        items = listing(api or self.api, status="all")["items"]
        return next(
            i for i in items if i["client_name"] == client_name and i["period_key"] == period
        )


@pytest.fixture
def world(tenants: Tenants, db_session: Session) -> World:
    return World(tenants, db_session)


@pytest.fixture
def ready(world: World, frozen: None) -> World:
    world.generate()
    return world


# ---- generation (COMP-2) ------------------------------------------------------------------


def test_generation_creates_one_task_per_applicable_active_client_and_nothing_else(
    world: World,
) -> None:
    sid = world.schedules["2026-10"]["id"]
    r = world.api.post(f"/api/compliance-schedules/{sid}/generate-tasks")
    assert r.json() == {
        "eligible_clients": 2,
        "created": 2,
        "already_existed": 0,
    }  # not Gamma, not archived Delta
    names = sorted(i["client_name"] for i in listing(world.api, status="all")["items"])
    assert names == ["Alpha Pvt Ltd", "Beta LLP"]


def test_running_generation_twice_never_duplicates(world: World, db_session: Session) -> None:
    sid = world.schedules["2026-10"]["id"]
    world.api.post(f"/api/compliance-schedules/{sid}/generate-tasks")
    again = world.api.post(f"/api/compliance-schedules/{sid}/generate-tasks").json()
    assert again == {"eligible_clients": 2, "created": 0, "already_existed": 2}
    rows = db_session.scalars(select(ComplianceTask).where(ComplianceTask.schedule_id == sid)).all()
    assert len(rows) == 2


def test_clients_who_get_the_type_later_are_picked_up_by_running_it_again(world: World) -> None:
    sid = world.schedules["2026-10"]["id"]
    world.api.post(f"/api/compliance-schedules/{sid}/generate-tasks")
    world.api.request(
        "PUT",
        f"/api/clients/{world.gamma.id}/compliance-types",
        json={"type_ids": [world.type["id"]]},
    )
    r = world.api.post(f"/api/compliance-schedules/{sid}/generate-tasks").json()
    assert (r["eligible_clients"], r["created"], r["already_existed"]) == (3, 1, 2)


def test_generation_is_admin_only_and_blocked_for_inactive_types(world: World) -> None:
    sid = world.schedules["2026-10"]["id"]
    assert (
        world.t.a.staff_api.post(f"/api/compliance-schedules/{sid}/generate-tasks").status_code
        == 403
    )
    world.api.patch(f"/api/compliance-types/{world.type['id']}", json={"is_active": False})
    assert world.api.post(f"/api/compliance-schedules/{sid}/generate-tasks").status_code == 409


def test_generation_is_audited_with_counts_and_no_client_names(
    world: World, db_session: Session
) -> None:
    world.generate("2026-10")
    entry = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "compliance_task.generated")
    ).one()
    assert entry.details == {
        "type_code": "monthly",
        "period_key": "2026-10",
        "eligible_clients": 2,
        "created": 2,
    }


# ---- derived status (COMP-3) --------------------------------------------------------------


def test_each_period_gets_the_status_its_due_date_implies(ready: World) -> None:
    for key, due, expected in PERIODS:
        for name in ("Alpha Pvt Ltd", "Beta LLP"):
            t = ready.task(name, key)
            assert (t["status"], t["effective_due_date"]) == (expected, due), (key, name)


def test_days_until_due_is_negative_when_overdue(ready: World) -> None:
    by_key = {
        t["period_key"]: t["days_until_due"] for t in listing(ready.api, status="all")["items"]
    }
    assert by_key == {"2026-10": -5, "2026-11": 0, "2026-12": 7, "2027-01": 8}


def test_status_follows_the_firms_midnight_not_the_servers(
    ready: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    due_today = "2026-11"
    # 23:30 on 10 Nov in Kolkata: still due today.
    monkeypatch.setattr(
        "app.services.tasks.utcnow", lambda: datetime(2026, 11, 10, 18, 0, tzinfo=UTC)
    )
    assert ready.task("Alpha Pvt Ltd", due_today)["status"] == "due_soon"
    # 00:30 on 11 Nov in Kolkata (still 10 Nov in UTC!): now overdue.
    monkeypatch.setattr(
        "app.services.tasks.utcnow", lambda: datetime(2026, 11, 10, 19, 0, tzinfo=UTC)
    )
    assert ready.task("Alpha Pvt Ltd", due_today)["status"] == "overdue"


def test_changing_the_firms_timezone_changes_when_things_become_overdue(
    ready: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.services.tasks.utcnow", lambda: datetime(2026, 11, 10, 19, 0, tzinfo=UTC)
    )
    assert (
        ready.task("Alpha Pvt Ltd", "2026-11")["status"] == "overdue"
    )  # Kolkata is already on the 11th
    assert (
        ready.api.patch("/api/firm/settings", json={"timezone": "America/New_York"}).status_code
        == 200
    )
    assert (
        ready.task("Alpha Pvt Ltd", "2026-11")["status"] == "due_soon"
    )  # New York is still on the 10th


def test_the_due_soon_window_is_configurable_per_firm(ready: World) -> None:
    ready.api.patch("/api/firm/settings", json={"due_soon_days": 1})
    status = {t["period_key"]: t["status"] for t in listing(ready.api, status="all")["items"]}
    assert status == {
        "2026-10": "overdue",
        "2026-11": "due_soon",
        "2026-12": "upcoming",
        "2027-01": "upcoming",
    }
    ready.api.patch("/api/firm/settings", json={"due_soon_days": 30})
    assert {t["status"] for t in listing(ready.api, status="all")["items"]} == {
        "overdue",
        "due_soon",
    }


def test_changing_a_periods_due_date_moves_every_task_without_touching_the_tasks(
    ready: World,
) -> None:
    sid = ready.schedules["2027-01"]["id"]
    ready.api.patch(f"/api/compliance-schedules/{sid}", json={"due_date": "2026-11-12"})
    assert (
        ready.task("Beta LLP", "2027-01")["status"] == "due_soon"
    )  # nothing was stored; it is derived


# ---- listing, filters, summary ------------------------------------------------------------


def test_default_list_is_open_work_ordered_by_due_date_then_client(ready: World) -> None:
    items = listing(ready.api)["items"]
    assert [(i["period_key"], i["client_name"]) for i in items][:4] == [
        ("2026-10", "Alpha Pvt Ltd"),
        ("2026-10", "Beta LLP"),
        ("2026-11", "Alpha Pvt Ltd"),
        ("2026-11", "Beta LLP"),
    ]
    assert len(items) == 8


@pytest.mark.parametrize(
    ("status", "expected"),
    [("overdue", 2), ("due_soon", 4), ("upcoming", 2), ("completed", 0), ("open", 8), ("all", 8)],
)
def test_status_filters(ready: World, status: str, expected: int) -> None:
    assert listing(ready.api, status=status)["total"] == expected


def test_summary_always_agrees_with_each_filtered_list(ready: World) -> None:
    ready.api.post(f"/api/compliance-tasks/{ready.task('Alpha Pvt Ltd', '2026-12')['id']}/complete")
    ready.api.post(f"/api/compliance-tasks/{ready.task('Beta LLP', '2026-10')['id']}/complete")
    s = summary(ready.api)
    for status in ("overdue", "due_soon", "upcoming", "completed"):
        assert s[status] == listing(ready.api, status=status)["total"], status
    assert (s["overdue"], s["due_soon"], s["upcoming"], s["completed"]) == (1, 3, 2, 2)
    assert s["today"] == "2026-11-10" and s["due_soon_days"] == 7
    assert (
        s["overdue"] + s["due_soon"] + s["upcoming"] + s["completed"]
        == listing(ready.api, status="all")["total"]
    )


def test_filters_by_type_client_period_assignee_and_date_range(ready: World) -> None:
    api = ready.api
    assert listing(api, client_id=ready.alpha.id, status="all")["total"] == 4
    assert listing(api, schedule_id=ready.schedules["2026-11"]["id"], status="all")["total"] == 2
    assert listing(api, compliance_type_id=ready.type["id"], status="all")["total"] == 8
    assert listing(api, compliance_type_id=uuid.uuid4(), status="all")["total"] == 0
    assert {
        t["client_name"]
        for t in listing(api, assigned_user_id=ready.t.a.staff.id, status="all")["items"]
    } == {"Alpha Pvt Ltd"}
    assert listing(api, due_from="2026-11-10", due_to="2026-11-17", status="all")["total"] == 4
    assert summary(api, client_id=ready.alpha.id)["overdue"] == 1


def test_sorting_and_pagination(ready: World) -> None:
    by_client = listing(ready.api, sort="client", status="all")["items"]
    assert (
        by_client[0]["client_name"] == "Alpha Pvt Ltd"
        and by_client[-1]["client_name"] == "Beta LLP"
    )
    newest = listing(ready.api, order="desc", status="all")["items"]
    assert newest[0]["period_key"] == "2027-01"
    page2 = ready.api.get("/api/compliance-tasks?status=all&page_size=3&page=3").json()
    assert (page2["total"], len(page2["items"])) == (8, 2)


@pytest.mark.parametrize(
    "query", ["status=weird", "page_size=101", "page=0", "sort=password", "due_from=31-12-2026"]
)
def test_invalid_list_parameters_are_rejected(ready: World, query: str) -> None:
    assert ready.api.get(f"/api/compliance-tasks?{query}").status_code == 422


def test_tasks_of_archived_clients_disappear_from_lists_and_counts_and_return_on_restore(
    ready: World,
) -> None:
    ready.api.post(f"/api/clients/{ready.alpha.id}/archive")
    assert {t["client_name"] for t in listing(ready.api, status="all")["items"]} == {"Beta LLP"}
    assert (
        sum(
            v
            for k, v in summary(ready.api).items()
            if k in ("overdue", "due_soon", "upcoming", "completed")
        )
        == 4
    )
    ready.api.post(f"/api/clients/{ready.alpha.id}/restore")
    assert listing(ready.api, status="all")["total"] == 8


# ---- completing (COMP-3) ------------------------------------------------------------------


def test_completing_and_reopening_a_task(ready: World, db_session: Session) -> None:
    t = ready.task("Alpha Pvt Ltd", "2026-10")
    done = ready.t.a.staff_api.post(f"/api/compliance-tasks/{t['id']}/complete")  # staff may
    assert done.status_code == 200 and done.json()["status"] == "completed"
    assert done.json()["completed_at"].startswith("2026-11-10T06:00")
    row = db_session.get(ComplianceTask, t["id"])
    assert row.completed_by_user_id == ready.t.a.staff.id  # type: ignore[union-attr]
    assert summary(ready.api)["overdue"] == 1  # Beta's is still overdue

    reopened = ready.api.post(f"/api/compliance-tasks/{t['id']}/reopen").json()
    assert reopened["status"] == "overdue" and reopened["completed_at"] is None


def test_complete_and_reopen_are_idempotent_and_audit_once(
    ready: World, db_session: Session
) -> None:
    tid = ready.task("Alpha Pvt Ltd", "2026-10")["id"]
    for _ in range(3):
        assert ready.api.post(f"/api/compliance-tasks/{tid}/complete").status_code == 200
    for _ in range(2):
        ready.api.post(f"/api/compliance-tasks/{tid}/reopen")
    actions = [
        a.action
        for a in db_session.scalars(select(AuditLog).order_by(AuditLog.created_at))
        if a.action.startswith("compliance_task.") and "generated" not in a.action
    ]
    assert actions == ["compliance_task.completed", "compliance_task.reopened"]


def test_a_completed_task_keeps_its_date_but_not_its_urgency(ready: World) -> None:
    tid = ready.task("Alpha Pvt Ltd", "2026-10")["id"]
    out = ready.api.post(f"/api/compliance-tasks/{tid}/complete").json()
    assert out["status"] == "completed" and out["days_until_due"] == -5


# ---- due-date overrides (COMP-4) ----------------------------------------------------------


def override(
    api: AuthedClient,
    tid: str,
    due: str = "2026-12-15",
    reason: str = "Client abroad until December",
):  # type: ignore[no-untyped-def]
    return api.request(
        "PUT",
        f"/api/compliance-tasks/{tid}/due-date-override",
        json={"due_date": due, "reason": reason},
    )


def test_an_override_needs_a_reason_and_changes_only_that_one_task(ready: World) -> None:
    alpha, beta = ready.task("Alpha Pvt Ltd", "2026-10"), ready.task("Beta LLP", "2026-10")
    r = override(ready.t.a.staff_api, alpha["id"])  # staff may
    assert r.status_code == 200
    out = r.json()
    assert (out["effective_due_date"], out["scheduled_due_date"], out["due_date_override"]) == (
        "2026-12-15",
        "2026-11-05",
        "2026-12-15",
    )
    assert out["override_reason"] == "Client abroad until December" and out["status"] == "upcoming"
    assert (
        ready.task("Beta LLP", "2026-10")["id"] == beta["id"]
        and ready.task("Beta LLP", "2026-10")["status"] == "overdue"
    )


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"due_date": "2026-12-15", "reason": ""}, 422),
        ({"due_date": "2026-12-15", "reason": "ab"}, 422),
        ({"due_date": "2026-12-15", "reason": "  x "}, 422),
        ({"due_date": "2026-12-15"}, 422),
        ({"reason": "no date given"}, 422),
        ({"due_date": "2101-01-01", "reason": "far future"}, 422),
        ({"due_date": "1999-01-01", "reason": "long ago"}, 422),
        ({"due_date": "2026-11-05", "reason": "same as scheduled"}, 422),
        ({"due_date": "2026-12-15", "reason": "ok reason", "completed_at": "2026-01-01"}, 422),
    ],
)
def test_invalid_overrides_are_refused_and_change_nothing(
    ready: World, body: dict[str, str], status: int
) -> None:
    t = ready.task("Alpha Pvt Ltd", "2026-10")
    assert (
        ready.api.request(
            "PUT", f"/api/compliance-tasks/{t['id']}/due-date-override", json=body
        ).status_code
        == status
    )
    assert ready.task("Alpha Pvt Ltd", "2026-10")["due_date_override"] is None


def test_the_audit_entry_records_before_after_scheduled_date_and_the_reason(
    ready: World, db_session: Session
) -> None:
    t = ready.task("Alpha Pvt Ltd", "2026-10")
    override(ready.api, t["id"], "2026-11-30", "Extension granted by the department")
    override(
        ready.api, t["id"], "2026-12-15", "Extension extended"
    )  # a second change: before = the first override
    entries = db_session.scalars(
        select(AuditLog)
        .where(AuditLog.action == "compliance_task.due_date_overridden")
        .order_by(AuditLog.created_at)
    ).all()
    assert [(e.details["from"], e.details["to"]) for e in entries] == [
        ("2026-11-05", "2026-11-30"),
        ("2026-11-30", "2026-12-15"),
    ]
    assert entries[0].details["reason"] == "Extension granted by the department"
    assert (
        entries[0].details["scheduled"] == "2026-11-05"
        and entries[0].actor_user_id == ready.t.a.admin.id
    )
    assert "Alpha" not in str(entries[0].details)  # the client is referred to by id only


def test_repeating_the_identical_override_is_a_noop_and_writes_no_audit(
    ready: World, db_session: Session
) -> None:
    tid = ready.task("Alpha Pvt Ltd", "2026-10")["id"]
    override(ready.api, tid)
    override(ready.api, tid)
    entries = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "compliance_task.due_date_overridden")
    ).all()
    assert len(entries) == 1


def test_removing_an_override_restores_the_scheduled_date(
    ready: World, db_session: Session
) -> None:
    tid = ready.task("Alpha Pvt Ltd", "2026-10")["id"]
    override(ready.api, tid)
    out = ready.api.request("DELETE", f"/api/compliance-tasks/{tid}/due-date-override").json()
    assert (
        out["effective_due_date"],
        out["due_date_override"],
        out["override_reason"],
        out["status"],
    ) == ("2026-11-05", None, None, "overdue")
    assert (
        ready.api.request("DELETE", f"/api/compliance-tasks/{tid}/due-date-override").status_code
        == 200
    )  # idempotent
    removed = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "compliance_task.override_removed")
    ).all()
    assert (
        len(removed) == 1
        and removed[0].details["from"] == "2026-12-15"
        and removed[0].details["to"] == "2026-11-05"
    )


def test_completed_tasks_must_be_reopened_before_their_date_can_change(ready: World) -> None:
    tid = ready.task("Alpha Pvt Ltd", "2026-10")["id"]
    ready.api.post(f"/api/compliance-tasks/{tid}/complete")
    assert override(ready.api, tid).status_code == 409
    assert (
        ready.api.request("DELETE", f"/api/compliance-tasks/{tid}/due-date-override").status_code
        == 409
    )
    ready.api.post(f"/api/compliance-tasks/{tid}/reopen")
    assert override(ready.api, tid).status_code == 200


def test_the_override_beats_a_later_change_to_the_scheduled_date(ready: World) -> None:
    t = ready.task("Alpha Pvt Ltd", "2026-10")
    override(ready.api, t["id"], "2026-12-15")
    ready.api.patch(
        f"/api/compliance-schedules/{ready.schedules['2026-10']['id']}",
        json={"due_date": "2026-11-06"},
    )
    after = ready.task("Alpha Pvt Ltd", "2026-10")
    assert (after["effective_due_date"], after["scheduled_due_date"]) == (
        "2026-12-15",
        "2026-11-06",
    )
    assert (
        ready.task("Beta LLP", "2026-10")["effective_due_date"] == "2026-11-06"
    )  # others follow the schedule


# ---- tenant isolation and archived clients ------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/compliance-tasks/{id}", None),
        ("POST", "/api/compliance-tasks/{id}/complete", None),
        ("POST", "/api/compliance-tasks/{id}/reopen", None),
        (
            "PUT",
            "/api/compliance-tasks/{id}/due-date-override",
            {"due_date": "2026-12-15", "reason": "hijack attempt"},
        ),
        ("DELETE", "/api/compliance-tasks/{id}/due-date-override", None),
    ],
)
def test_other_firms_task_looks_exactly_like_a_missing_task(
    ready: World, method: str, path: str, body: dict[str, str] | None
) -> None:
    tid = ready.task("Alpha Pvt Ltd", "2026-10")["id"]
    kw = {"json": body} if body else {}
    cross = ready.t.b.api.request(method, path.format(id=tid), **kw)
    missing = ready.t.b.api.request(method, path.format(id=uuid.uuid4()), **kw)
    assert cross.status_code == 404 and (cross.status_code, cross.json()) == (
        missing.status_code,
        missing.json(),
    )


def test_other_firms_see_nothing_and_cannot_generate_or_delete(ready: World) -> None:
    b = ready.t.b.api
    assert listing(b, status="all")["total"] == 0
    assert (
        sum(
            v
            for k, v in summary(b).items()
            if k in ("overdue", "due_soon", "upcoming", "completed")
        )
        == 0
    )
    sid = ready.schedules["2026-10"]["id"]
    assert b.post(f"/api/compliance-schedules/{sid}/generate-tasks").status_code == 404
    assert b.request("DELETE", f"/api/compliance-schedules/{sid}").status_code == 404


def test_failed_cross_firm_attempts_change_nothing(ready: World) -> None:
    t = ready.task("Alpha Pvt Ltd", "2026-10")
    ready.t.b.api.post(f"/api/compliance-tasks/{t['id']}/complete")
    override(ready.t.b.api, t["id"])
    after = ready.task("Alpha Pvt Ltd", "2026-10")
    assert (after["status"], after["due_date_override"]) == ("overdue", None)


def test_actions_on_a_task_of_an_archived_client_are_refused_until_restored(ready: World) -> None:
    tid = ready.task("Alpha Pvt Ltd", "2026-10")["id"]
    ready.api.post(f"/api/clients/{ready.alpha.id}/archive")
    assert (
        ready.api.post(f"/api/compliance-tasks/{tid}/complete").status_code == 404
    )  # hidden, like a missing task
    ready.api.post(f"/api/clients/{ready.alpha.id}/restore")
    assert ready.api.post(f"/api/compliance-tasks/{tid}/complete").status_code == 200


def test_anonymous_requests_are_rejected(ready: World) -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    anon = TestClient(app)
    for path in ("/api/compliance-tasks", "/api/compliance-tasks/summary", "/api/firm/settings"):
        assert anon.get(path).status_code == 401


# ---- the SQL filters and counts must agree with the status shown on each task -------------


def _ids_by_displayed_status(api: AuthedClient) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {
        "overdue": set(),
        "due_soon": set(),
        "upcoming": set(),
        "completed": set(),
    }
    for item in listing(api, status="all")["items"]:
        out[item["status"]].add(item["id"])
    return out


def test_filters_and_summary_agree_with_each_tasks_displayed_status_even_with_overrides(
    ready: World,
) -> None:
    """Regression guard: if the SQL ignored overrides, an extended task would be shown as
    'upcoming' yet still listed and counted as 'overdue'."""
    extend = ready.task("Alpha Pvt Ltd", "2026-10")  # overdue -> pushed far into the future
    bring_forward = ready.task("Alpha Pvt Ltd", "2027-01")  # upcoming -> pulled to yesterday
    lands_on_today = ready.task("Beta LLP", "2026-12")  # due soon -> exactly today
    done = ready.task("Beta LLP", "2026-10")  # overdue -> completed
    override(ready.api, extend["id"], "2027-03-01", "Client abroad")
    override(ready.api, bring_forward["id"], "2026-11-09", "Moved up by the department")
    override(ready.api, lands_on_today["id"], "2026-11-10", "Filing planned for today")
    ready.api.post(f"/api/compliance-tasks/{done['id']}/complete")

    displayed = _ids_by_displayed_status(ready.api)
    assert extend["id"] in displayed["upcoming"] and bring_forward["id"] in displayed["overdue"]
    s = summary(ready.api)
    for status in ("overdue", "due_soon", "upcoming", "completed"):
        listed = {i["id"] for i in listing(ready.api, status=status)["items"]}
        assert listed == displayed[status], status  # same tasks, not just the same number
        assert s[status] == len(displayed[status]), status


def test_ordering_and_date_ranges_use_the_effective_date_not_the_scheduled_one(
    ready: World,
) -> None:
    first = ready.task("Alpha Pvt Ltd", "2026-10")  # scheduled first (5 Nov)
    override(ready.api, first["id"], "2027-06-30", "Long extension")
    items = listing(ready.api, status="all")["items"]
    assert items[-1]["id"] == first["id"]  # it now sorts LAST, by its effective date
    assert first["id"] not in {
        i["id"]
        for i in listing(ready.api, due_from="2026-11-01", due_to="2026-11-30", status="all")[
            "items"
        ]
    }
    assert first["id"] in {
        i["id"]
        for i in listing(ready.api, due_from="2027-06-01", due_to="2027-06-30", status="all")[
            "items"
        ]
    }


def test_removing_an_override_puts_the_task_back_in_its_original_bucket(ready: World) -> None:
    t = ready.task("Alpha Pvt Ltd", "2026-10")
    override(ready.api, t["id"], "2027-03-01", "Client abroad")
    assert t["id"] not in {i["id"] for i in listing(ready.api, status="overdue")["items"]}
    ready.api.request("DELETE", f"/api/compliance-tasks/{t['id']}/due-date-override")
    assert t["id"] in {i["id"] for i in listing(ready.api, status="overdue")["items"]}


def test_the_service_itself_refuses_a_missing_reason_even_when_called_without_the_api(
    ready: World, db_session: Session
) -> None:
    """Defence in depth: other code (automation, scripts) will call the service directly."""
    from datetime import date

    from app.services.tasks import set_override

    t = ready.task("Alpha Pvt Ltd", "2026-10")
    for reason in ("", "  ", "ab", " a "):
        with pytest.raises(ValueError, match="reason"):
            set_override(
                db_session,
                ready.t.a.firm,
                ready.t.a.admin,
                uuid.UUID(t["id"]),
                date(2026, 12, 15),
                reason,
            )
