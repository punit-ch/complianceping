import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import AdminUser, CurrentUser
from app.db.session import get_db
from app.schemas.client import Page
from app.schemas.tasks import (
    FirmSettingsOut,
    FirmSettingsUpdate,
    GenerateResult,
    OverrideRequest,
    PurgeResult,
    StatusFilter,
    TaskOut,
    TaskSummary,
)
from app.services import compliance as compliance_service
from app.services import firms as firm_service
from app.services import tasks as service
from app.services.compliance import ComplianceConflict, ComplianceNotFound
from app.services.tasks import TaskConflict, TaskFilters, TaskNotFound

router = APIRouter(tags=["tasks"])
Db = Annotated[Session, Depends(get_db)]

NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")


def _conflict(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


def _filters(
    status_: StatusFilter,
    compliance_type_id: uuid.UUID | None,
    schedule_id: uuid.UUID | None,
    client_id: uuid.UUID | None,
    assigned_user_id: uuid.UUID | None,
    due_from: date | None,
    due_to: date | None,
    sort: Literal["due", "client"] = "due",
    order: Literal["asc", "desc"] = "asc",
) -> TaskFilters:
    return TaskFilters(
        status=status_,
        compliance_type_id=compliance_type_id,
        schedule_id=schedule_id,
        client_id=client_id,
        assigned_user_id=assigned_user_id,
        due_from=due_from,
        due_to=due_to,
        sort=sort,
        order=order,
    )


@router.get("/compliance-tasks", response_model=Page[TaskOut])
def list_tasks(
    ctx: CurrentUser,
    db: Db,
    status_: Annotated[StatusFilter, Query(alias="status")] = "open",
    compliance_type_id: uuid.UUID | None = None,
    schedule_id: uuid.UUID | None = None,
    client_id: uuid.UUID | None = None,
    assigned_user_id: uuid.UUID | None = None,
    due_from: date | None = None,
    due_to: date | None = None,
    sort: Literal["due", "client"] = "due",
    order: Literal["asc", "desc"] = "asc",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> Page[TaskOut]:
    f = _filters(
        status_,
        compliance_type_id,
        schedule_id,
        client_id,
        assigned_user_id,
        due_from,
        due_to,
        sort,
        order,
    )
    items, total = service.list_tasks(db, ctx.firm, f, page, page_size)
    return Page[TaskOut](items=items, total=total, page=page, page_size=page_size)


@router.get("/compliance-tasks/summary", response_model=TaskSummary)
def task_summary(
    ctx: CurrentUser,
    db: Db,
    compliance_type_id: uuid.UUID | None = None,
    schedule_id: uuid.UUID | None = None,
    client_id: uuid.UUID | None = None,
    assigned_user_id: uuid.UUID | None = None,
    due_from: date | None = None,
    due_to: date | None = None,
) -> TaskSummary:
    f = _filters(
        "all", compliance_type_id, schedule_id, client_id, assigned_user_id, due_from, due_to
    )
    return TaskSummary(**service.summary(db, ctx.firm, f))


@router.get("/compliance-tasks/{task_id}", response_model=TaskOut)
def get_task(task_id: uuid.UUID, ctx: CurrentUser, db: Db) -> TaskOut:
    try:
        return service.get_task(db, ctx.firm, task_id)
    except TaskNotFound:
        raise NOT_FOUND from None


@router.post("/compliance-tasks/{task_id}/complete", response_model=TaskOut)
def complete(task_id: uuid.UUID, ctx: CurrentUser, db: Db) -> TaskOut:
    try:
        out = service.complete_task(db, ctx.firm, ctx.user, task_id)
    except TaskNotFound:
        raise NOT_FOUND from None
    except TaskConflict as exc:
        raise _conflict(exc) from None
    db.commit()
    return out


@router.post("/compliance-tasks/{task_id}/reopen", response_model=TaskOut)
def reopen(task_id: uuid.UUID, ctx: CurrentUser, db: Db) -> TaskOut:
    try:
        out = service.reopen_task(db, ctx.firm, ctx.user, task_id)
    except TaskNotFound:
        raise NOT_FOUND from None
    except TaskConflict as exc:
        raise _conflict(exc) from None
    db.commit()
    return out


@router.put("/compliance-tasks/{task_id}/due-date-override", response_model=TaskOut)
def set_override(task_id: uuid.UUID, body: OverrideRequest, ctx: CurrentUser, db: Db) -> TaskOut:
    try:
        out = service.set_override(db, ctx.firm, ctx.user, task_id, body.due_date, body.reason)
    except TaskNotFound:
        raise NOT_FOUND from None
    except TaskConflict as exc:
        raise _conflict(exc) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    db.commit()
    return out


@router.delete("/compliance-tasks/{task_id}/due-date-override", response_model=TaskOut)
def clear_override(task_id: uuid.UUID, ctx: CurrentUser, db: Db) -> TaskOut:
    try:
        out = service.clear_override(db, ctx.firm, ctx.user, task_id)
    except TaskNotFound:
        raise NOT_FOUND from None
    except TaskConflict as exc:
        raise _conflict(exc) from None
    db.commit()
    return out


# ---- admin: generation, deleting a period, demo purge, firm settings ----------------------


@router.post("/compliance-schedules/{schedule_id}/generate-tasks", response_model=GenerateResult)
def generate(schedule_id: uuid.UUID, ctx: AdminUser, db: Db) -> GenerateResult:
    try:
        eligible, created = service.generate_tasks(db, ctx.firm_id, ctx.user, schedule_id)
    except ComplianceNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Schedule not found") from None
    except TaskConflict as exc:
        raise _conflict(exc) from None
    db.commit()
    return GenerateResult(
        eligible_clients=eligible, created=created, already_existed=eligible - created
    )


@router.delete("/compliance-schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(schedule_id: uuid.UUID, ctx: AdminUser, db: Db) -> Response:
    try:
        compliance_service.delete_schedule(db, ctx.firm_id, ctx.user, schedule_id)
    except ComplianceNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Schedule not found") from None
    except ComplianceConflict as exc:
        raise _conflict(exc) from None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/compliance/demo/purge", response_model=PurgeResult)
def purge_demo(ctx: AdminUser, db: Db) -> PurgeResult:
    try:
        counts = compliance_service.purge_demo(db, ctx.firm_id, ctx.user)
    except ComplianceConflict as exc:
        raise _conflict(exc) from None
    db.commit()
    return PurgeResult(**counts)


@router.get("/firm/settings", response_model=FirmSettingsOut)
def get_settings(ctx: CurrentUser) -> FirmSettingsOut:
    return FirmSettingsOut(
        name=ctx.firm.name, timezone=ctx.firm.timezone, due_soon_days=ctx.firm.due_soon_days
    )


@router.patch("/firm/settings", response_model=FirmSettingsOut)
def update_settings(body: FirmSettingsUpdate, ctx: AdminUser, db: Db) -> FirmSettingsOut:
    try:
        firm = firm_service.update_firm_settings(
            db, ctx.firm, ctx.user, body.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    db.commit()
    return FirmSettingsOut(name=firm.name, timezone=firm.timezone, due_soon_days=firm.due_soon_days)
