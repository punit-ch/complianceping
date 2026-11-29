"""Compliance catalog use cases: types, schedule periods (with due dates) and applicability.

No deadline is ever defined in code. Every due date is a row entered by a person, with a note
saying where it came from. Services flush but never commit; routes commit.
"""

import calendar
import re
import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete, func, literal, select
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Client,
    ClientComplianceType,
    ComplianceSchedule,
    ComplianceTask,
    ComplianceType,
    User,
)
from app.schemas.compliance import (
    ApplyRequest,
    ComplianceTypeCreate,
    ComplianceTypeUpdate,
    ScheduleCreate,
    ScheduleUpdate,
)
from app.services import clients as client_service
from app.services.audit import record_audit


class ComplianceNotFound(Exception):
    pass


class ComplianceConflict(Exception):
    """Well-formed but not allowed in the current state (HTTP 409)."""


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32].strip("-")
    return slug if len(slug) >= 2 else f"type-{uuid.uuid4().hex[:6]}"


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


# ---- types --------------------------------------------------------------------------------


def get_type_or_404(db: Session, firm_id: uuid.UUID, type_id: uuid.UUID) -> ComplianceType:
    row = db.scalar(
        select(ComplianceType).where(
            ComplianceType.firm_id == firm_id, ComplianceType.id == type_id
        )
    )
    if row is None:  # identical for "missing" and "another firm's"
        raise ComplianceNotFound
    return row


def list_types(
    db: Session, firm_id: uuid.UUID, include_inactive: bool
) -> list[tuple[ComplianceType, int, int]]:
    stmt = select(ComplianceType).where(ComplianceType.firm_id == firm_id)
    if not include_inactive:
        stmt = stmt.where(ComplianceType.is_active.is_(True))
    types = list(db.scalars(stmt.order_by(ComplianceType.name, ComplianceType.id)))
    schedule_rows = db.execute(
        select(ComplianceSchedule.compliance_type_id, func.count())
        .where(ComplianceSchedule.firm_id == firm_id)
        .group_by(ComplianceSchedule.compliance_type_id)
    )
    schedule_counts = {row[0]: row[1] for row in schedule_rows}
    client_rows = db.execute(
        select(ClientComplianceType.compliance_type_id, func.count())
        .join(
            Client,
            (Client.firm_id == ClientComplianceType.firm_id)
            & (Client.id == ClientComplianceType.client_id),
        )
        .where(ClientComplianceType.firm_id == firm_id, Client.archived_at.is_(None))
        .group_by(ClientComplianceType.compliance_type_id)
    )
    client_counts = {row[0]: row[1] for row in client_rows}
    return [(t, schedule_counts.get(t.id, 0), client_counts.get(t.id, 0)) for t in types]


def create_type(
    db: Session, firm_id: uuid.UUID, actor: User, data: ComplianceTypeCreate
) -> ComplianceType:
    code = data.code or slugify(data.name)
    row = ComplianceType(
        firm_id=firm_id,
        code=code,
        name=data.name,
        description=data.description,
        frequency=data.frequency,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        raise ComplianceConflict(f"A compliance type with code “{code}” already exists") from None
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="compliance_type.created",
        entity_type="compliance_type",
        entity_id=row.id,
        details={"code": code, "name": data.name, "frequency": data.frequency},
    )
    return row


def update_type(
    db: Session, firm_id: uuid.UUID, actor: User, type_id: uuid.UUID, data: ComplianceTypeUpdate
) -> ComplianceType:
    row = get_type_or_404(db, firm_id, type_id)
    diff: dict[str, dict[str, Any]] = {}
    for field, value in data.model_dump(exclude_unset=True).items():
        old = getattr(row, field)
        if old != value:
            diff[field] = {"from": old, "to": value}
            setattr(row, field, value)
    if not diff:
        return row
    db.flush()
    action = "compliance_type.updated"
    if "is_active" in diff:
        action = "compliance_type.reactivated" if row.is_active else "compliance_type.deactivated"
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action=action,
        entity_type="compliance_type",
        entity_id=row.id,
        details={"code": row.code, "changes": diff},
    )
    return row


# ---- schedules ----------------------------------------------------------------------------


def get_schedule_or_404(
    db: Session, firm_id: uuid.UUID, schedule_id: uuid.UUID
) -> ComplianceSchedule:
    row = db.scalar(
        select(ComplianceSchedule).where(
            ComplianceSchedule.firm_id == firm_id, ComplianceSchedule.id == schedule_id
        )
    )
    if row is None:
        raise ComplianceNotFound
    return row


def list_schedules(db: Session, firm_id: uuid.UUID, type_id: uuid.UUID) -> list[ComplianceSchedule]:
    get_type_or_404(db, firm_id, type_id)
    return list(
        db.scalars(
            select(ComplianceSchedule)
            .where(
                ComplianceSchedule.firm_id == firm_id,
                ComplianceSchedule.compliance_type_id == type_id,
            )
            .order_by(ComplianceSchedule.due_date, ComplianceSchedule.period_key)
        )
    )


def _require_active(ctype: ComplianceType) -> None:
    if not ctype.is_active:
        raise ComplianceConflict("This compliance type is inactive. Reactivate it first.")


def create_schedule(
    db: Session, firm_id: uuid.UUID, actor: User, type_id: uuid.UUID, data: ScheduleCreate
) -> ComplianceSchedule:
    ctype = get_type_or_404(db, firm_id, type_id)
    _require_active(ctype)
    row = ComplianceSchedule(firm_id=firm_id, compliance_type_id=ctype.id, **data.model_dump())
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        raise ComplianceConflict(
            f"Period “{data.period_key}” already exists for this type"
        ) from None
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="compliance_schedule.created",
        entity_type="compliance_schedule",
        entity_id=row.id,
        details={
            "type_code": ctype.code,
            "period_key": data.period_key,
            "due_date": _iso(data.due_date),
        },
    )
    return row


def bulk_create_schedules(
    db: Session, firm_id: uuid.UUID, actor: User, type_id: uuid.UUID, items: list[ScheduleCreate]
) -> list[ComplianceSchedule]:
    """All-or-nothing: if any period exists or repeats in the request, nothing is created."""
    ctype = get_type_or_404(db, firm_id, type_id)
    _require_active(ctype)
    keys = [i.period_key for i in items]
    repeated = sorted({k for k in keys if keys.count(k) > 1})
    existing = set(
        db.scalars(
            select(ComplianceSchedule.period_key).where(
                ComplianceSchedule.firm_id == firm_id,
                ComplianceSchedule.compliance_type_id == ctype.id,
                ComplianceSchedule.period_key.in_(keys),
            )
        )
    )
    clashes = sorted(existing | set(repeated))
    if clashes:
        raise ComplianceConflict("These periods already exist or repeat: " + ", ".join(clashes))
    rows = [
        ComplianceSchedule(firm_id=firm_id, compliance_type_id=ctype.id, **i.model_dump())
        for i in items
    ]
    db.add_all(rows)
    db.flush()
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="compliance_schedule.bulk_created",
        entity_type="compliance_type",
        entity_id=ctype.id,
        details={"type_code": ctype.code, "count": len(rows), "period_keys": keys},
    )
    return rows


def update_schedule(
    db: Session, firm_id: uuid.UUID, actor: User, schedule_id: uuid.UUID, data: ScheduleUpdate
) -> ComplianceSchedule:
    row = get_schedule_or_404(db, firm_id, schedule_id)
    changes = data.model_dump(exclude_unset=True)
    new_start = changes.get("period_start", row.period_start)
    new_end = changes.get("period_end", row.period_end)
    if new_end < new_start:
        raise ValueError("Period end cannot be before period start")
    diff: dict[str, dict[str, Any]] = {}
    for field, value in changes.items():
        old = getattr(row, field)
        if old != value:
            diff[field] = {"from": _iso(old), "to": _iso(value)}
            setattr(row, field, value)
    if not diff:
        return row
    db.flush()
    ctype = db.get(ComplianceType, row.compliance_type_id)
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="compliance_schedule.updated",
        entity_type="compliance_schedule",
        entity_id=row.id,
        details={
            "type_code": ctype.code if ctype else None,
            "period_key": row.period_key,
            "changes": diff,
        },
    )
    return row


# ---- applicability ------------------------------------------------------------------------


def types_for_client(db: Session, firm_id: uuid.UUID, client_id: uuid.UUID) -> list[ComplianceType]:
    client_service.get_or_404(db, firm_id, client_id)
    return list(
        db.scalars(
            select(ComplianceType)
            .join(
                ClientComplianceType,
                (ClientComplianceType.firm_id == ComplianceType.firm_id)
                & (ClientComplianceType.compliance_type_id == ComplianceType.id),
            )
            .where(ComplianceType.firm_id == firm_id, ClientComplianceType.client_id == client_id)
            .order_by(ComplianceType.name, ComplianceType.id)
        )
    )


def set_client_types(
    db: Session, firm_id: uuid.UUID, actor: User, client_id: uuid.UUID, type_ids: list[uuid.UUID]
) -> list[ComplianceType]:
    """Replace the set of compliance types that apply to one client."""
    client = client_service.get_or_404(db, firm_id, client_id)
    if client.archived_at is not None:
        raise client_service.ClientArchived
    wanted = set(type_ids)
    found = {
        t.id: t
        for t in db.scalars(
            select(ComplianceType).where(
                ComplianceType.firm_id == firm_id, ComplianceType.id.in_(wanted)
            )
        )
    }
    if len(found) != len(wanted):
        raise ValueError("One or more compliance types were not found")
    current = {t.id: t for t in types_for_client(db, firm_id, client_id)}
    to_add = wanted - current.keys()
    to_remove = current.keys() - wanted
    for tid in to_add:
        if not found[tid].is_active:
            raise ComplianceConflict(f"“{found[tid].name}” is inactive and cannot be added")
    if to_remove:
        db.execute(
            delete(ClientComplianceType).where(
                ClientComplianceType.firm_id == firm_id,
                ClientComplianceType.client_id == client_id,
                ClientComplianceType.compliance_type_id.in_(to_remove),
            )
        )
    db.add_all(
        ClientComplianceType(firm_id=firm_id, client_id=client_id, compliance_type_id=tid)
        for tid in to_add
    )
    db.flush()
    if to_add or to_remove:
        record_audit(
            db,
            firm_id=firm_id,
            actor_user_id=actor.id,
            action="client.compliance_types_updated",
            entity_type="client",
            entity_id=client_id,
            details={
                "added": sorted(found[t].code for t in to_add),
                "removed": sorted(current[t].code for t in to_remove),
            },
        )
    return types_for_client(db, firm_id, client_id)


def apply_to_clients(
    db: Session, firm_id: uuid.UUID, actor: User, type_id: uuid.UUID, selector: ApplyRequest
) -> tuple[int, int]:
    """Apply a type to many clients at once. Idempotent: existing rows are left alone.
    Returns (matched_clients, newly_added)."""
    ctype = get_type_or_404(db, firm_id, type_id)
    _require_active(ctype)
    chosen = select(Client.id).where(Client.firm_id == firm_id, Client.archived_at.is_(None))
    if selector.client_types:
        chosen = chosen.where(Client.client_type.in_([t.value for t in selector.client_types]))
    matched = db.scalar(select(func.count()).select_from(chosen.subquery())) or 0

    insert = (
        pg_insert(ClientComplianceType)
        .from_select(
            ["firm_id", "client_id", "compliance_type_id"],
            select(
                literal(firm_id, UUID(as_uuid=True)),
                chosen.subquery().c.id,
                literal(ctype.id, UUID(as_uuid=True)),
            ),
        )
        .on_conflict_do_nothing(index_elements=["firm_id", "client_id", "compliance_type_id"])
        .returning(ClientComplianceType.id)
    )
    added = len(db.execute(insert).all())
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="compliance_type.applied",
        entity_type="compliance_type",
        entity_id=ctype.id,
        details={
            "code": ctype.code,
            "selector": "all_active"
            if selector.all_active
            else [t.value for t in selector.client_types or []],
            "matched_clients": matched,
            "added": added,
        },
    )
    return matched, added


# ---- demo data ----------------------------------------------------------------------------

DEMO_NOTE = "DEMO DATA: invented date, not a real deadline."


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def seed_demo(db: Session, firm_id: uuid.UUID, actor_id: uuid.UUID | None, today: date) -> int:
    """Create clearly-labelled sample types and periods around `today`. Returns how many types
    were created (0 if demo data already exists). The due dates are invented on purpose."""
    exists = db.scalar(
        select(ComplianceType.id).where(
            ComplianceType.firm_id == firm_id, ComplianceType.is_demo.is_(True)
        )
    )
    if exists:
        return 0

    def add_type(code: str, name: str, frequency: str) -> ComplianceType:
        row = ComplianceType(
            firm_id=firm_id,
            code=code,
            name=name,
            frequency=frequency,
            is_demo=True,
            description="Sample type from the demo seed. Delete or deactivate before real use.",
        )
        db.add(row)
        db.flush()
        return row

    def add_period(
        ctype: ComplianceType, key: str, label: str, start: date, end: date, due: date
    ) -> None:
        db.add(
            ComplianceSchedule(
                firm_id=firm_id,
                compliance_type_id=ctype.id,
                period_key=key,
                label=f"DEMO {label}",
                period_start=start,
                period_end=end,
                due_date=due,
                source_note=DEMO_NOTE,
                is_demo=True,
            )
        )

    monthly = add_type("demo-monthly", "DEMO · Monthly filing", "monthly")
    for delta in (-1, 0, 1, 2):
        y, m = _shift_month(today.year, today.month, delta)
        start, end = _month_bounds(y, m)
        add_period(
            monthly,
            f"{y}-{m:02d}",
            f"{calendar.month_name[m]} {y}",
            start,
            end,
            end + timedelta(days=10),
        )

    quarterly = add_type("demo-quarterly", "DEMO · Quarterly filing", "quarterly")
    quarter = (today.month - 1) // 3
    for delta in (0, 1):
        q_index = quarter + delta
        y, q = today.year + q_index // 4, q_index % 4
        start = date(y, q * 3 + 1, 1)
        end = _month_bounds(y, q * 3 + 3)[1]
        add_period(
            quarterly, f"{y}-Q{q + 1}", f"Q{q + 1} {y}", start, end, end + timedelta(days=15)
        )

    annual = add_type("demo-annual", "DEMO · Annual return", "annual")
    for y in (today.year, today.year + 1):
        add_period(annual, str(y), f"Year {y}", date(y, 1, 1), date(y, 12, 31), date(y + 1, 1, 31))

    db.flush()
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor_id,
        action="compliance.demo_seeded",
        actor_type="user" if actor_id else "system",
        details={"types": 3},
    )
    return 3


# ---- deleting a period, and removing demo data -------------------------------------------


def delete_schedule(db: Session, firm_id: uuid.UUID, actor: User, schedule_id: uuid.UUID) -> None:
    """Remove a mistaken period. Refused once any task exists for it, so work is never lost."""
    row = get_schedule_or_404(db, firm_id, schedule_id)
    task_count = (
        db.scalar(
            select(func.count())
            .select_from(ComplianceTask)
            .where(ComplianceTask.firm_id == firm_id, ComplianceTask.schedule_id == row.id)
        )
        or 0
    )
    if task_count:
        noun = "task exists" if task_count == 1 else "tasks exist"
        raise ComplianceConflict(
            f"{task_count} {noun} for this period, so it cannot be deleted. "
            "Correct its dates instead."
        )
    ctype = db.get(ComplianceType, row.compliance_type_id)
    details = {
        "type_code": ctype.code if ctype else None,
        "period_key": row.period_key,
        "due_date": _iso(row.due_date),
    }
    db.delete(row)
    db.flush()
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="compliance_schedule.deleted",
        entity_type="compliance_schedule",
        entity_id=row.id,
        details=details,
    )


def purge_demo(db: Session, firm_id: uuid.UUID, actor: User) -> dict[str, int]:
    """Delete everything created by the demo seed (flagged is_demo), and nothing else.
    Refuses if a demo type has been given real periods, rather than deleting real data."""
    demo_type_ids = select(ComplianceType.id).where(
        ComplianceType.firm_id == firm_id, ComplianceType.is_demo.is_(True)
    )
    real_periods = (
        db.scalar(
            select(func.count())
            .select_from(ComplianceSchedule)
            .where(
                ComplianceSchedule.firm_id == firm_id,
                ComplianceSchedule.compliance_type_id.in_(demo_type_ids),
                ComplianceSchedule.is_demo.is_(False),
            )
        )
        or 0
    )
    if real_periods:
        raise ComplianceConflict(
            "A demo type contains periods that are not demo data. "
            "Delete those periods (or move on to real types) before removing demo data."
        )
    demo_schedule_ids = select(ComplianceSchedule.id).where(
        ComplianceSchedule.firm_id == firm_id, ComplianceSchedule.is_demo.is_(True)
    )
    tasks = db.execute(
        delete(ComplianceTask)
        .where(ComplianceTask.firm_id == firm_id, ComplianceTask.schedule_id.in_(demo_schedule_ids))
        .returning(ComplianceTask.id)
    ).all()
    applicability = db.execute(
        delete(ClientComplianceType)
        .where(
            ClientComplianceType.firm_id == firm_id,
            ClientComplianceType.compliance_type_id.in_(demo_type_ids),
        )
        .returning(ClientComplianceType.id)
    ).all()
    schedules = db.execute(
        delete(ComplianceSchedule)
        .where(ComplianceSchedule.firm_id == firm_id, ComplianceSchedule.is_demo.is_(True))
        .returning(ComplianceSchedule.id)
    ).all()
    types = db.execute(
        delete(ComplianceType)
        .where(ComplianceType.firm_id == firm_id, ComplianceType.is_demo.is_(True))
        .returning(ComplianceType.id)
    ).all()
    counts = {
        "types": len(types),
        "schedules": len(schedules),
        "tasks": len(tasks),
        "applicability_rows": len(applicability),
    }
    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor.id,
        action="compliance.demo_purged",
        details=counts,
    )
    return counts
