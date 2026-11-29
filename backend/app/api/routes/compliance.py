import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import AdminUser, CurrentUser
from app.db.session import get_db
from app.models import ComplianceType
from app.schemas.compliance import (
    ApplyRequest,
    ApplyResult,
    ClientTypesReplace,
    ComplianceTypeBrief,
    ComplianceTypeCreate,
    ComplianceTypeOut,
    ComplianceTypeUpdate,
    ScheduleBulkCreate,
    ScheduleCreate,
    ScheduleOut,
    ScheduleUpdate,
)
from app.services import compliance as service
from app.services.clients import ClientArchived, ClientNotFound
from app.services.compliance import ComplianceConflict, ComplianceNotFound

router = APIRouter(tags=["compliance"])
Db = Annotated[Session, Depends(get_db)]


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


def _type_out(ctype: ComplianceType, schedules: int = 0, clients: int = 0) -> ComplianceTypeOut:
    out = ComplianceTypeOut.model_validate(ctype)
    out.schedule_count, out.client_count = schedules, clients
    return out


# ---- types --------------------------------------------------------------------------------


@router.get("/compliance-types", response_model=list[ComplianceTypeOut])
def list_types(
    ctx: CurrentUser, db: Db, include_inactive: Annotated[bool, Query()] = False
) -> list[ComplianceTypeOut]:
    rows = service.list_types(db, ctx.firm_id, include_inactive)
    return [_type_out(t, s, c) for t, s, c in rows]


@router.post("/compliance-types", response_model=ComplianceTypeOut, status_code=201)
def create_type(body: ComplianceTypeCreate, ctx: AdminUser, db: Db) -> ComplianceTypeOut:
    try:
        row = service.create_type(db, ctx.firm_id, ctx.user, body)
    except ComplianceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    db.commit()
    return _type_out(row)


@router.patch("/compliance-types/{type_id}", response_model=ComplianceTypeOut)
def update_type(
    type_id: uuid.UUID, body: ComplianceTypeUpdate, ctx: AdminUser, db: Db
) -> ComplianceTypeOut:
    try:
        row = service.update_type(db, ctx.firm_id, ctx.user, type_id, body)
    except ComplianceNotFound:
        raise _not_found("Compliance type") from None
    db.commit()
    return _type_out(row)


# ---- schedules ----------------------------------------------------------------------------


@router.get("/compliance-types/{type_id}/schedules", response_model=list[ScheduleOut])
def list_schedules(type_id: uuid.UUID, ctx: CurrentUser, db: Db) -> list[ScheduleOut]:
    try:
        rows = service.list_schedules(db, ctx.firm_id, type_id)
    except ComplianceNotFound:
        raise _not_found("Compliance type") from None
    return [ScheduleOut.model_validate(r) for r in rows]


@router.post("/compliance-types/{type_id}/schedules", response_model=ScheduleOut, status_code=201)
def create_schedule(
    type_id: uuid.UUID, body: ScheduleCreate, ctx: AdminUser, db: Db
) -> ScheduleOut:
    try:
        row = service.create_schedule(db, ctx.firm_id, ctx.user, type_id, body)
    except ComplianceNotFound:
        raise _not_found("Compliance type") from None
    except ComplianceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    db.commit()
    return ScheduleOut.model_validate(row)


@router.post(
    "/compliance-types/{type_id}/schedules/bulk",
    response_model=list[ScheduleOut],
    status_code=201,
)
def bulk_create_schedules(
    type_id: uuid.UUID, body: ScheduleBulkCreate, ctx: AdminUser, db: Db
) -> list[ScheduleOut]:
    try:
        rows = service.bulk_create_schedules(db, ctx.firm_id, ctx.user, type_id, body.schedules)
    except ComplianceNotFound:
        raise _not_found("Compliance type") from None
    except ComplianceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    db.commit()
    return [ScheduleOut.model_validate(r) for r in rows]


@router.patch("/compliance-schedules/{schedule_id}", response_model=ScheduleOut)
def update_schedule(
    schedule_id: uuid.UUID, body: ScheduleUpdate, ctx: AdminUser, db: Db
) -> ScheduleOut:
    try:
        row = service.update_schedule(db, ctx.firm_id, ctx.user, schedule_id, body)
    except ComplianceNotFound:
        raise _not_found("Schedule") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    db.commit()
    return ScheduleOut.model_validate(row)


# ---- applicability ------------------------------------------------------------------------


@router.get("/clients/{client_id}/compliance-types", response_model=list[ComplianceTypeBrief])
def client_types(client_id: uuid.UUID, ctx: CurrentUser, db: Db) -> list[ComplianceTypeBrief]:
    try:
        rows = service.types_for_client(db, ctx.firm_id, client_id)
    except ClientNotFound:
        raise _not_found("Client") from None
    return [ComplianceTypeBrief.model_validate(r) for r in rows]


@router.put("/clients/{client_id}/compliance-types", response_model=list[ComplianceTypeBrief])
def set_client_types(
    client_id: uuid.UUID, body: ClientTypesReplace, ctx: CurrentUser, db: Db
) -> list[ComplianceTypeBrief]:
    try:
        rows = service.set_client_types(db, ctx.firm_id, ctx.user, client_id, body.type_ids)
    except ClientNotFound:
        raise _not_found("Client") from None
    except ClientArchived:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Client is archived; restore it before editing"
        ) from None
    except ComplianceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    db.commit()
    return [ComplianceTypeBrief.model_validate(r) for r in rows]


@router.post("/compliance-types/{type_id}/applicability", response_model=ApplyResult)
def apply_to_clients(type_id: uuid.UUID, body: ApplyRequest, ctx: AdminUser, db: Db) -> ApplyResult:
    try:
        matched, added = service.apply_to_clients(db, ctx.firm_id, ctx.user, type_id, body)
    except ComplianceNotFound:
        raise _not_found("Compliance type") from None
    except ComplianceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    db.commit()
    return ApplyResult(matched_clients=matched, added=added, already_applied=matched - added)
