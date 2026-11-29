import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.db.session import get_db
from app.repositories.clients import ClientFilters, list_clients
from app.schemas.client import (
    ClientCreate,
    ClientOut,
    ClientUpdate,
    ImportRequest,
    ImportResult,
    Page,
)
from app.services import clients as service
from app.services.client_import import ImportFileError, import_clients
from app.services.clients import ClientArchived, ClientNotFound, InvalidAssignee

router = APIRouter(prefix="/clients", tags=["clients"])
Db = Annotated[Session, Depends(get_db)]

NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Client not found")


def _unprocessable_assignee() -> HTTPException:
    return HTTPException(422, "Assigned user must be an active user in your firm")


@router.get("", response_model=Page[ClientOut])
def list_(
    ctx: CurrentUser,
    db: Db,
    search: Annotated[str | None, Query(max_length=100)] = None,
    assigned_user_id: uuid.UUID | None = None,
    client_type: Annotated[str | None, Query(max_length=20)] = None,
    status_: Annotated[Literal["active", "archived", "all"], Query(alias="status")] = "active",
    sort: Literal["name", "created_at"] = "name",
    order: Literal["asc", "desc"] = "asc",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> Page[ClientOut]:
    filters = ClientFilters(
        search=search,
        assigned_user_id=assigned_user_id,
        client_type=client_type,
        status=status_,
        sort=sort,
        order=order,
    )
    rows, total = list_clients(db, ctx.firm_id, filters, page, page_size)
    return Page[ClientOut](
        items=[ClientOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=ClientOut, status_code=status.HTTP_201_CREATED)
def create(body: ClientCreate, ctx: CurrentUser, db: Db) -> ClientOut:
    try:
        client = service.create_client(db, ctx.firm_id, body)
    except InvalidAssignee:
        raise _unprocessable_assignee() from None
    db.commit()
    return ClientOut.model_validate(client)


MAX_IMPORT_BODY_BYTES = 3_000_000


IMPORT_TEMPLATE = (
    "Name,Type,Email,Phone,Notes,Assigned To\r\n"
    "Example Traders (delete this row),proprietorship,example@example.com,"
    "+91 98765 43210,GST monthly,\r\n"
    "Example Family HUF (delete this row),huf,,,,\r\n"
)


@router.get("/import/template")
def import_template(ctx: CurrentUser) -> Response:
    """A starter CSV with the accepted column names. Login required like every other endpoint."""
    return Response(
        content="\ufeff" + IMPORT_TEMPLATE,  # BOM so Excel opens it as UTF-8
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="clients-template.csv"'},
    )


@router.post("/import", response_model=ImportResult)
def import_(body: ImportRequest, request: Request, ctx: CurrentUser, db: Db) -> ImportResult:
    """Validate (dry_run=true, the default) or perform a CSV import of clients."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_IMPORT_BODY_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The file is too large (max 2 MB)."
        )
    try:
        report = import_clients(db, ctx.firm_id, ctx.user, body.csv_text, dry_run=body.dry_run)
    except ImportFileError as exc:
        raise HTTPException(422, str(exc)) from None
    db.commit()
    return ImportResult.model_validate(report, from_attributes=True)


@router.get("/{client_id}", response_model=ClientOut)
def read(client_id: uuid.UUID, ctx: CurrentUser, db: Db) -> ClientOut:
    try:
        return ClientOut.model_validate(service.get_or_404(db, ctx.firm_id, client_id))
    except ClientNotFound:
        raise NOT_FOUND from None


@router.patch("/{client_id}", response_model=ClientOut)
def update(client_id: uuid.UUID, body: ClientUpdate, ctx: CurrentUser, db: Db) -> ClientOut:
    try:
        client = service.update_client(db, ctx.firm_id, client_id, body)
    except ClientNotFound:
        raise NOT_FOUND from None
    except InvalidAssignee:
        raise _unprocessable_assignee() from None
    except ClientArchived:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Client is archived; restore it before editing"
        ) from None
    db.commit()
    return ClientOut.model_validate(client)


@router.post("/{client_id}/archive", response_model=ClientOut)
def archive(client_id: uuid.UUID, ctx: CurrentUser, db: Db) -> ClientOut:
    try:
        client = service.archive_client(db, ctx.firm_id, client_id)
    except ClientNotFound:
        raise NOT_FOUND from None
    db.commit()
    return ClientOut.model_validate(client)


@router.post("/{client_id}/restore", response_model=ClientOut)
def restore(client_id: uuid.UUID, ctx: CurrentUser, db: Db) -> ClientOut:
    try:
        client = service.restore_client(db, ctx.firm_id, client_id)
    except ClientNotFound:
        raise NOT_FOUND from None
    db.commit()
    return ClientOut.model_validate(client)
