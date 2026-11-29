"""Compliance task use cases.

A task's status is never stored: it is derived from the effective due date (the override if
there is one, otherwise the schedule's date) and "today" in the FIRM's timezone. Services flush
but never commit; routes commit.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, func, literal, select, true
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.models import (
    Client,
    ClientComplianceType,
    ComplianceSchedule,
    ComplianceTask,
    ComplianceType,
    Firm,
    User,
)
from app.schemas.tasks import TaskOut
from app.services.audit import record_audit


class TaskNotFound(Exception):
    pass


class TaskConflict(Exception):
    """Well-formed but not allowed in the current state (HTTP 409)."""


def firm_today(firm: Firm, now: datetime | None = None) -> date:
    """The current calendar date for the firm, NOT for the server: just after midnight in India
    it is still "yesterday" in UTC, and a deadline must flip to overdue at the firm's midnight."""
    return (now or utcnow()).astimezone(ZoneInfo(firm.timezone)).date()


def derive_status(
    completed_at: datetime | None, effective_due: date, today: date, window_days: int
) -> Literal["upcoming", "due_soon", "overdue", "completed"]:
    if completed_at is not None:
        return "completed"
    if effective_due < today:
        return "overdue"
    if effective_due <= today + timedelta(days=window_days):
        return "due_soon"
    return "upcoming"


def _effective_due() -> ColumnElement[date]:
    return func.coalesce(ComplianceTask.due_date_override, ComplianceSchedule.due_date)


def _status_clause(status: str, today: date, window_days: int) -> ColumnElement[bool]:
    effective = _effective_due()
    open_ = ComplianceTask.completed_at.is_(None)
    horizon = today + timedelta(days=window_days)
    if status == "completed":
        return ComplianceTask.completed_at.is_not(None)
    if status == "open":
        return open_
    if status == "overdue":
        return and_(open_, effective < today)
    if status == "due_soon":
        return and_(open_, effective >= today, effective <= horizon)
    if status == "upcoming":
        return and_(open_, effective > horizon)
    return true()


@dataclass(frozen=True)
class TaskFilters:
    status: str = "open"
    compliance_type_id: uuid.UUID | None = None
    schedule_id: uuid.UUID | None = None
    client_id: uuid.UUID | None = None
    assigned_user_id: uuid.UUID | None = None
    due_from: date | None = None
    due_to: date | None = None
    sort: Literal["due", "client"] = "due"
    order: Literal["asc", "desc"] = "asc"


# Typed as Any on purpose: SQLAlchemy 2.0 and 2.1 type multi-column select() differently, and these
# are internal helpers whose results are fully covered by tests.
def _joined(firm_id: uuid.UUID) -> Any:
    """Tasks joined to their schedule, type and client, always scoped to one firm. Tasks of
    archived clients are excluded: nobody is working those obligations."""
    return (
        select(ComplianceTask, ComplianceSchedule, ComplianceType, Client)
        .join(
            ComplianceSchedule,
            (ComplianceSchedule.firm_id == ComplianceTask.firm_id)
            & (ComplianceSchedule.id == ComplianceTask.schedule_id),
        )
        .join(
            ComplianceType,
            (ComplianceType.firm_id == ComplianceSchedule.firm_id)
            & (ComplianceType.id == ComplianceSchedule.compliance_type_id),
        )
        .join(
            Client,
            (Client.firm_id == ComplianceTask.firm_id) & (Client.id == ComplianceTask.client_id),
        )
        .where(ComplianceTask.firm_id == firm_id, Client.archived_at.is_(None))
    )


def _apply_filters(stmt: Any, f: TaskFilters) -> Any:
    effective = _effective_due()
    if f.compliance_type_id:
        stmt = stmt.where(ComplianceType.id == f.compliance_type_id)
    if f.schedule_id:
        stmt = stmt.where(ComplianceSchedule.id == f.schedule_id)
    if f.client_id:
        stmt = stmt.where(Client.id == f.client_id)
    if f.assigned_user_id:
        stmt = stmt.where(Client.assigned_user_id == f.assigned_user_id)
    if f.due_from:
        stmt = stmt.where(effective >= f.due_from)
    if f.due_to:
        stmt = stmt.where(effective <= f.due_to)
    return stmt


def _to_out(
    task: ComplianceTask,
    schedule: ComplianceSchedule,
    ctype: ComplianceType,
    client: Client,
    today: date,
    window_days: int,
) -> TaskOut:
    effective = task.due_date_override or schedule.due_date
    return TaskOut(
        id=task.id,
        client_id=client.id,
        client_name=client.name,
        compliance_type_id=ctype.id,
        type_code=ctype.code,
        type_name=ctype.name,
        schedule_id=schedule.id,
        period_key=schedule.period_key,
        period_label=schedule.label,
        scheduled_due_date=schedule.due_date,
        due_date_override=task.due_date_override,
        override_reason=task.override_reason,
        effective_due_date=effective,
        status=derive_status(task.completed_at, effective, today, window_days),
        days_until_due=(effective - today).days,
        completed_at=task.completed_at,
        is_demo=schedule.is_demo,
    )


def list_tasks(
    db: Session, firm: Firm, f: TaskFilters, page: int, page_size: int, now: datetime | None = None
) -> tuple[list[TaskOut], int]:
    today = firm_today(firm, now)
    stmt = _apply_filters(_joined(firm.id), f).where(
        _status_clause(f.status, today, firm.due_soon_days)
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    effective = _effective_due()
    due_order = effective.asc() if f.order == "asc" else effective.desc()
    name_order = Client.name.asc() if f.order == "asc" else Client.name.desc()
    ordering = (
        [due_order, Client.name, ComplianceTask.id]
        if f.sort == "due"
        else [name_order, effective, ComplianceTask.id]
    )
    rows = db.execute(
        stmt.order_by(*ordering).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return [_to_out(t, s, c, cl, today, firm.due_soon_days) for t, s, c, cl in rows], total


def summary(db: Session, firm: Firm, f: TaskFilters, now: datetime | None = None) -> dict[str, Any]:
    """Counts per status for the same filters (the status filter itself is ignored)."""
    today = firm_today(firm, now)
    window = firm.due_soon_days
    stmt = _apply_filters(
        select(
            func.count().filter(_status_clause("overdue", today, window)),
            func.count().filter(_status_clause("due_soon", today, window)),
            func.count().filter(_status_clause("upcoming", today, window)),
            func.count().filter(_status_clause("completed", today, window)),
        )
        .select_from(ComplianceTask)
        .join(
            ComplianceSchedule,
            (ComplianceSchedule.firm_id == ComplianceTask.firm_id)
            & (ComplianceSchedule.id == ComplianceTask.schedule_id),
        )
        .join(
            ComplianceType,
            (ComplianceType.firm_id == ComplianceSchedule.firm_id)
            & (ComplianceType.id == ComplianceSchedule.compliance_type_id),
        )
        .join(
            Client,
            (Client.firm_id == ComplianceTask.firm_id) & (Client.id == ComplianceTask.client_id),
        )
        .where(ComplianceTask.firm_id == firm.id, Client.archived_at.is_(None)),
        f,
    )
    overdue, due_soon, upcoming, completed = db.execute(stmt).one()
    return {
        "overdue": overdue,
        "due_soon": due_soon,
        "upcoming": upcoming,
        "completed": completed,
        "today": today,
        "due_soon_days": window,
    }


def _load(db: Session, firm_id: uuid.UUID, task_id: uuid.UUID) -> tuple[Any, ...]:
    row = db.execute(_joined(firm_id).where(ComplianceTask.id == task_id)).one_or_none()
    if row is None:  # identical for "missing", "another firm's" and "belongs to an archived client"
        raise TaskNotFound
    return tuple(row)


def get_task(db: Session, firm: Firm, task_id: uuid.UUID, now: datetime | None = None) -> TaskOut:
    task, schedule, ctype, client = _load(db, firm.id, task_id)
    return _to_out(task, schedule, ctype, client, firm_today(firm, now), firm.due_soon_days)


def _audit_context(
    schedule: ComplianceSchedule, ctype: ComplianceType, client: Client
) -> dict[str, Any]:
    # Ids and codes only: no client names in the audit log.
    return {"type_code": ctype.code, "period_key": schedule.period_key, "client_id": str(client.id)}


def generate_tasks(
    db: Session, firm_id: uuid.UUID, actor: User, schedule_id: uuid.UUID
) -> tuple[int, int]:
    """One task per active client the schedule's type applies to. Safe to run repeatedly: the
    database's unique constraint turns repeats into no-ops. Returns (eligible, created)."""
    from app.services.compliance import get_schedule_or_404

    schedule = get_schedule_or_404(db, firm_id, schedule_id)
    ctype = db.get(ComplianceType, schedule.compliance_type_id)
    assert ctype is not None
    if not ctype.is_active:
        raise TaskConflict("This compliance type is inactive. Reactivate it first.")

    eligible = (
        select(ClientComplianceType.client_id)
        .join(
            Client,
            (Client.firm_id == ClientComplianceType.firm_id)
            & (Client.id == ClientComplianceType.client_id),
        )
        .where(
            ClientComplianceType.firm_id == firm_id,
            ClientComplianceType.compliance_type_id == ctype.id,
            Client.archived_at.is_(None),
        )
        .subquery()
    )
    eligible_count = db.scalar(select(func.count()).select_from(eligible)) or 0
    insert = (
        pg_insert(ComplianceTask)
        .from_select(
            ["firm_id", "client_id", "schedule_id"],
            select(
                literal(firm_id, UUID(as_uuid=True)),
                eligible.c.client_id,
                literal(schedule.id, UUID(as_uuid=True)),
            ),
        )
        .on_conflict_do_nothing(index_elements=["firm_id", "client_id", "schedule_id"])
        .returning(ComplianceTask.id)
    )
    created = len(db.execute(insert).all())
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="compliance_task.generated",
        entity_type="compliance_schedule",
        entity_id=schedule.id,
        details={
            "type_code": ctype.code,
            "period_key": schedule.period_key,
            "eligible_clients": eligible_count,
            "created": created,
        },
    )
    return eligible_count, created


def _require_workable(client: Client) -> None:
    if client.archived_at is not None:
        raise TaskConflict("The client is archived. Restore it first.")


def complete_task(
    db: Session, firm: Firm, actor: User, task_id: uuid.UUID, now: datetime | None = None
) -> TaskOut:
    task, schedule, ctype, client = _load(db, firm.id, task_id)
    _require_workable(client)
    moment = now or utcnow()
    actor_id = actor.id  # read BEFORE mutating: a lazy load here would autoflush a half-set row
    if task.completed_at is None:
        task.completed_at = moment
        task.completed_by_user_id = actor_id
        db.flush()
        record_audit(
            db,
            firm_id=firm.id,
            actor_user_id=actor.id,
            action="compliance_task.completed",
            entity_type="compliance_task",
            entity_id=task.id,
            details=_audit_context(schedule, ctype, client),
        )
    return _to_out(task, schedule, ctype, client, firm_today(firm, moment), firm.due_soon_days)


def reopen_task(
    db: Session, firm: Firm, actor: User, task_id: uuid.UUID, now: datetime | None = None
) -> TaskOut:
    task, schedule, ctype, client = _load(db, firm.id, task_id)
    _require_workable(client)
    if task.completed_at is not None:
        task.completed_at = None
        task.completed_by_user_id = None
        db.flush()
        record_audit(
            db,
            firm_id=firm.id,
            actor_user_id=actor.id,
            action="compliance_task.reopened",
            entity_type="compliance_task",
            entity_id=task.id,
            details=_audit_context(schedule, ctype, client),
        )
    return _to_out(task, schedule, ctype, client, firm_today(firm, now), firm.due_soon_days)


def set_override(
    db: Session,
    firm: Firm,
    actor: User,
    task_id: uuid.UUID,
    due_date: date,
    reason: str,
    now: datetime | None = None,
) -> TaskOut:
    task, schedule, ctype, client = _load(db, firm.id, task_id)
    _require_workable(client)
    if task.completed_at is not None:
        raise TaskConflict("This task is completed. Reopen it before changing its due date.")
    reason = reason.strip()
    if len(reason) < 3:
        raise ValueError("Please give a reason for the new due date")
    before = task.due_date_override or schedule.due_date
    if due_date == schedule.due_date and task.due_date_override is None:
        raise ValueError("That is already the scheduled due date")
    if task.due_date_override == due_date and task.override_reason == reason:
        return _to_out(task, schedule, ctype, client, firm_today(firm, now), firm.due_soon_days)
    actor_id = actor.id  # read BEFORE mutating (see complete_task)
    task.due_date_override = due_date
    task.override_reason = reason
    task.overridden_by_user_id = actor_id
    task.overridden_at = now or utcnow()
    db.flush()
    record_audit(
        db,
        firm_id=firm.id,
        actor_user_id=actor.id,
        action="compliance_task.due_date_overridden",
        entity_type="compliance_task",
        entity_id=task.id,
        details={
            **_audit_context(schedule, ctype, client),
            "from": before.isoformat(),
            "to": due_date.isoformat(),
            "scheduled": schedule.due_date.isoformat(),
            "reason": reason,
        },
    )
    return _to_out(task, schedule, ctype, client, firm_today(firm, now), firm.due_soon_days)


def clear_override(
    db: Session, firm: Firm, actor: User, task_id: uuid.UUID, now: datetime | None = None
) -> TaskOut:
    task, schedule, ctype, client = _load(db, firm.id, task_id)
    _require_workable(client)
    if task.completed_at is not None:
        raise TaskConflict("This task is completed. Reopen it before changing its due date.")
    if task.due_date_override is not None:
        before = task.due_date_override
        task.due_date_override = None
        task.override_reason = None
        task.overridden_by_user_id = None
        task.overridden_at = None
        db.flush()
        record_audit(
            db,
            firm_id=firm.id,
            actor_user_id=actor.id,
            action="compliance_task.override_removed",
            entity_type="compliance_task",
            entity_id=task.id,
            details={
                **_audit_context(schedule, ctype, client),
                "from": before.isoformat(),
                "to": schedule.due_date.isoformat(),
            },
        )
    return _to_out(task, schedule, ctype, client, firm_today(firm, now), firm.due_soon_days)
