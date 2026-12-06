"""API routes for document requests."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.db.session import get_db
from app.models.document import (
    ChecklistTemplate,
    DocumentRequest,
    DocumentStatus,
    UploadedDocument,
    UploadedVia,
    UploadLink,
)
from app.models.firm import Firm
from app.models.task import ComplianceTask
from app.schemas.document import (
    BulkDocumentRequestCreate,
    ChecklistTemplateCreate,
    ChecklistTemplateListItem,
    ChecklistTemplateRead,
    ChecklistTemplateUpdate,
    DocumentMetricsResponse,
    DocumentRequestCreate,
    DocumentRequestRead,
    DocumentRequestTransition,
    DocumentRequestUpdate,
    DocumentRequestWithFiles,
    MissingCountsResponse,
    PublicDocumentRequestInfo,
    PublicUploadLinkInfo,
    PublicUploadRequest,
    PublicUploadUrlResponse,
    UploadedDocumentRead,
    UploadLinkCreate,
    UploadLinkRead,
    UploadLinkWithToken,
    UploadUrlResponse,
)
from app.services import documents as doc_service
from app.services.storage import LocalStorageDriver, get_storage_driver

router = APIRouter(tags=["documents"])


# ===== Checklist Template Routes =====


@router.post(
    "/checklist-templates",
    response_model=ChecklistTemplateRead,
    status_code=status.HTTP_201_CREATED,
)
def create_checklist_template(
    data: ChecklistTemplateCreate,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> ChecklistTemplate:
    """Create a new checklist template."""
    template = doc_service.create_checklist_template(db, ctx.firm_id, ctx.user.id, data)
    db.commit()
    return template


@router.get("/checklist-templates", response_model=list[ChecklistTemplateListItem])
def list_checklist_templates(
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> list[ChecklistTemplateListItem]:
    """List all checklist templates for the firm."""
    templates = doc_service.list_checklist_templates(db, ctx.firm_id)
    return [
        ChecklistTemplateListItem(
            id=t.id,
            firm_id=t.firm_id,
            name=t.name,
            description=t.description,
            created_by_user_id=t.created_by_user_id,
            created_at=t.created_at,
            updated_at=t.updated_at,
            items=[
                {
                    "id": item.id,
                    "firm_id": item.firm_id,
                    "template_id": item.template_id,
                    "position": item.position,
                    "name": item.name,
                    "description": item.description,
                    "required": item.required,
                    "created_at": item.created_at,
                    "updated_at": item.updated_at,
                }
                for item in t.items
            ],
            item_count=len(t.items),
        )
        for t in templates
    ]


@router.get("/checklist-templates/{template_id}", response_model=ChecklistTemplateRead)
def get_checklist_template(
    template_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> ChecklistTemplate:
    """Get a checklist template by ID."""
    template = doc_service.get_checklist_template(db, ctx.firm_id, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Checklist template not found")
    return template


@router.patch("/checklist-templates/{template_id}", response_model=ChecklistTemplateRead)
def update_checklist_template(
    template_id: UUID,
    data: ChecklistTemplateUpdate,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> ChecklistTemplate | None:
    """Update a checklist template."""
    template = doc_service.update_checklist_template(db, ctx.firm_id, template_id, data)
    if not template:
        raise HTTPException(status_code=404, detail="Checklist template not found")
    db.commit()
    return template


@router.delete("/checklist-templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_checklist_template(
    template_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> None:
    """Delete a checklist template."""
    deleted = doc_service.delete_checklist_template(db, ctx.firm_id, template_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Checklist template not found")
    db.commit()


# ===== Document Request Routes =====


@router.post(
    "/compliance-tasks/{task_id}/document-requests",
    response_model=list[DocumentRequestRead],
    status_code=status.HTTP_201_CREATED,
)
def create_document_requests(
    task_id: UUID,
    data: BulkDocumentRequestCreate | list[DocumentRequestCreate],
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> list[DocumentRequest]:
    """Create document requests for a compliance task."""
    if isinstance(data, BulkDocumentRequestCreate):
        requests = data.requests
    else:
        requests = data

    try:
        created = doc_service.create_document_requests(db, ctx.firm_id, task_id, requests)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except IntegrityError as e:
        db.rollback()
        if "uq_document_request_task_position" in str(e.orig):
            raise HTTPException(
                status_code=409, detail="Position already exists for this task"
            ) from e
        raise
    db.commit()
    return created


@router.get(
    "/compliance-tasks/{task_id}/document-requests",
    response_model=list[DocumentRequestWithFiles],
)
def list_document_requests(
    task_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> list[DocumentRequestWithFiles]:
    """List all document requests for a task."""
    try:
        requests = doc_service.list_document_requests(db, ctx.firm_id, task_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return [
        DocumentRequestWithFiles(
            id=r.id,
            firm_id=r.firm_id,
            task_id=r.task_id,
            position=r.position,
            name=r.name,
            description=r.description,
            required=r.required,
            status=r.status,
            requested_at=r.requested_at,
            submitted_at=r.submitted_at,
            reviewed_at=r.reviewed_at,
            reviewed_by_user_id=r.reviewed_by_user_id,
            review_comment=r.review_comment,
            created_at=r.created_at,
            updated_at=r.updated_at,
            uploaded_documents=[
                UploadedDocumentRead(
                    id=d.id,
                    firm_id=d.firm_id,
                    request_id=d.request_id,
                    filename=d.filename,
                    content_type=d.content_type,
                    size_bytes=d.size_bytes,
                    uploaded_via=d.uploaded_via,
                    uploaded_by_user_id=d.uploaded_by_user_id,
                    created_at=d.created_at,
                    updated_at=d.updated_at,
                )
                for d in r.uploaded_documents
            ],
        )
        for r in requests
    ]


@router.get(
    "/document-requests/{request_id}",
    response_model=DocumentRequestWithFiles,
)
def get_document_request(
    request_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> DocumentRequest | None:
    """Get a document request with uploaded files."""
    req = doc_service.get_document_request_with_files(db, ctx.firm_id, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Document request not found")
    return req


@router.patch(
    "/document-requests/{request_id}",
    response_model=DocumentRequestRead,
)
def update_document_request(
    request_id: UUID,
    data: DocumentRequestUpdate,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> DocumentRequest | None:
    """Update a document request."""
    req = doc_service.update_document_request(db, ctx.firm_id, request_id, data)
    if not req:
        raise HTTPException(status_code=404, detail="Document request not found")
    db.commit()
    return req


@router.delete("/document-requests/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document_request(
    request_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> None:
    """Delete a document request."""
    deleted = doc_service.delete_document_request(db, ctx.firm_id, request_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document request not found")
    db.commit()


# ===== State Machine Routes =====


@router.post(
    "/document-requests/{request_id}/transition",
    response_model=DocumentRequestRead,
)
def transition_document_request(
    request_id: UUID,
    data: DocumentRequestTransition,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> DocumentRequest | None:
    """Transition a document request status (staff only)."""
    try:
        req = doc_service.transition_document_request(
            db=db,
            firm_id=ctx.firm_id,
            request_id=request_id,
            new_status=DocumentStatus(data.status),
            actor_user_id=ctx.user.id,
            actor_type="user",
            comment=data.comment,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not req:
        raise HTTPException(status_code=404, detail="Document request not found")
    db.commit()
    return req


@router.get(
    "/document-requests/{request_id}/events",
    response_model=list[dict[str, Any]],
)
def get_document_request_events(
    request_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Get all events for a document request."""
    # First verify the request exists and belongs to this firm
    req = doc_service.get_document_request(db, ctx.firm_id, request_id)
    if not req:
        raise HTTPException(status_code=404, detail="Document request not found")
    events = doc_service.get_document_request_events(db, ctx.firm_id, request_id)
    return [
        {
            "id": e.id,
            "firm_id": e.firm_id,
            "request_id": e.request_id,
            "from_status": e.from_status,
            "to_status": e.to_status,
            "actor_type": e.actor_type,
            "actor_user_id": e.actor_user_id,
            "comment": e.comment,
            "created_at": e.created_at,
        }
        for e in events
    ]


# ===== File Upload Routes =====


@router.post(
    "/document-requests/{request_id}/upload-url",
    response_model=UploadUrlResponse,
)
async def get_upload_url(
    request_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
    filename: str = Form(...),
    content_type: str = Form(...),
    size_bytes: int = Form(...),
) -> UploadUrlResponse:
    """Get a pre-signed upload URL for a document."""
    try:
        upload_url, storage_key, headers, expires_at = await doc_service.get_upload_url(
            db=db,
            firm_id=ctx.firm_id,
            request_id=request_id,
            filename=filename,
            content_type=content_type,
            size_bytes=size_bytes,
            uploaded_by_user_id=ctx.user.id,
            uploaded_via=UploadedVia.STAFF,
        )
    except ValueError as e:
        # Differentiate between not found (404) and validation errors (400)
        if "not found" in str(e).lower():
            raise HTTPException(status_code=404, detail=str(e)) from e
        raise HTTPException(status_code=400, detail=str(e)) from e

    return UploadUrlResponse(
        upload_url=upload_url,
        storage_key=storage_key,
        headers=headers,
        expires_at=expires_at,
    )


@router.post(
    "/document-requests/{request_id}/confirm-upload",
    response_model=UploadedDocumentRead,
)
async def confirm_upload(
    request_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
    storage_key: str = Form(...),
    filename: str = Form(...),
    content_type: str = Form(...),
    size_bytes: int = Form(...),
) -> UploadedDocument:
    """Confirm a file upload and create the document record."""
    try:
        uploaded = await doc_service.confirm_upload(
            db=db,
            firm_id=ctx.firm_id,
            request_id=request_id,
            storage_key=storage_key,
            filename=filename,
            content_type=content_type,
            size_bytes=size_bytes,
            uploaded_by_user_id=ctx.user.id,
            uploaded_via=UploadedVia.STAFF,
        )
    except ValueError as e:
        # Differentiate between not found (404) and validation errors (400)
        if "not found" in str(e).lower():
            raise HTTPException(status_code=404, detail=str(e)) from e
        raise HTTPException(status_code=400, detail=str(e)) from e
    db.commit()
    return uploaded


@router.post(
    "/document-requests/{request_id}/file",
    response_model=UploadedDocumentRead,
)
async def upload_file_direct(
    request_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
    file: UploadFile | None = None,
) -> UploadedDocument:
    if file is None:
        raise HTTPException(status_code=400, detail="File is required")
    """Direct file upload (multipart/form-data) for staff."""
    # Read file content
    content = await file.read()
    size_bytes = len(content)

    # Validate
    if size_bytes > 10_485_760:
        raise HTTPException(status_code=413, detail="File size exceeds 10MB limit")
    if file.content_type not in {"application/pdf", "image/jpeg", "image/png"}:
        raise HTTPException(status_code=400, detail="Invalid file type")

    try:
        # Get upload URL and upload to storage
        upload_url, storage_key, headers, expires_at = await doc_service.get_upload_url(
            db=db,
            firm_id=ctx.firm_id,
            request_id=request_id,
            filename=file.filename or "unknown",
            content_type=file.content_type or "application/octet-stream",
            size_bytes=size_bytes,
            uploaded_by_user_id=ctx.user.id,
            uploaded_via=UploadedVia.STAFF,
        )

        # Upload to storage
        driver = get_storage_driver()
        if hasattr(driver, "save_file"):
            await driver.save_file(storage_key, content)
        else:
            # For R2, we'd need to use the presigned URL - but for direct upload
            # we can just save to local if using local driver
            raise HTTPException(
                status_code=501, detail="Direct upload only supported with local storage"
            )

        # Confirm upload
        uploaded = await doc_service.confirm_upload(
            db=db,
            firm_id=ctx.firm_id,
            request_id=request_id,
            storage_key=storage_key,
            filename=file.filename or "unknown",
            content_type=file.content_type or "application/octet-stream",
            size_bytes=size_bytes,
            uploaded_by_user_id=ctx.user.id,
            uploaded_via=UploadedVia.STAFF,
        )
        db.commit()
        return uploaded
    except ValueError as e:
        # Differentiate between not found (404) and validation errors (400)
        if "not found" in str(e).lower():
            raise HTTPException(status_code=404, detail=str(e)) from e
        raise HTTPException(status_code=400, detail=str(e)) from e


# ===== Local Storage Routes =====


@router.put("/internal/storage/local/upload/{storage_key:path}")
async def upload_to_local_storage(storage_key: str, request: Request) -> dict[str, str]:
    """Handle uploads returned by the local storage presigned-URL implementation."""
    content_type = request.headers.get("content-type", "")
    if content_type not in {"application/pdf", "image/jpeg", "image/png"}:
        raise HTTPException(status_code=400, detail="Invalid file type")

    content = await request.body()
    if len(content) > 10_485_760:
        raise HTTPException(status_code=413, detail="File size exceeds 10MB limit")

    driver = get_storage_driver()
    if not hasattr(driver, "save_file"):
        raise HTTPException(status_code=501, detail="Local storage is not configured")
    try:
        await driver.save_file(storage_key, content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"storage_key": storage_key}


@router.get("/internal/storage/local/download/{storage_key:path}")
def download_from_local_storage(
    storage_key: str,
    ctx: CurrentUser,
) -> Response:
    """Download a file from private local storage for authenticated staff."""
    driver = get_storage_driver()
    if not isinstance(driver, LocalStorageDriver):
        raise HTTPException(status_code=501, detail="Local storage is not configured")
    if not storage_key.startswith(f"{ctx.firm_id}/"):
        raise HTTPException(status_code=404, detail="File not found")
    try:
        full_path = driver._get_full_path(storage_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not full_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return Response(content=full_path.read_bytes(), media_type="application/octet-stream")


# ===== Upload Link Routes =====


@router.post(
    "/compliance-tasks/{task_id}/upload-links",
    response_model=UploadLinkWithToken,
    status_code=status.HTTP_201_CREATED,
)
def create_upload_link(
    task_id: UUID,
    data: UploadLinkCreate,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> UploadLinkWithToken:
    """Create a public upload link for a compliance task."""
    try:
        link, token = doc_service.create_upload_link(db, ctx.firm_id, task_id, ctx.user.id, data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    db.commit()

    return UploadLinkWithToken(
        id=link.id,
        firm_id=link.firm_id,
        task_id=link.task_id,
        expires_in_days=link.expires_in_days,
        expires_at=link.expires_at,
        created_by_user_id=link.created_by_user_id,
        revoked_at=link.revoked_at,
        revoked_by_user_id=link.revoked_by_user_id,
        last_used_at=link.last_used_at,
        use_count=link.use_count,
        created_at=link.created_at,
        updated_at=link.updated_at,
        token=token,
    )


@router.get(
    "/compliance-tasks/{task_id}/upload-links",
    response_model=list[UploadLinkRead],
)
def list_upload_links(
    task_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> Sequence[UploadLink]:
    """List all upload links for a task."""
    try:
        links = doc_service.list_upload_links(db, ctx.firm_id, task_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return links


@router.post(
    "/upload-links/{link_id}/revoke",
    response_model=UploadLinkRead,
)
def revoke_upload_link(
    link_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> UploadLink | None:
    """Revoke an upload link."""
    link = doc_service.revoke_upload_link(db, ctx.firm_id, link_id, ctx.user.id)
    if not link:
        raise HTTPException(status_code=404, detail="Upload link not found")
    db.commit()
    return link


# ===== Public Upload Routes (no auth) =====


@router.get(
    "/public/upload/{token}",
    response_model=PublicUploadLinkInfo,
)
def get_public_upload_link(
    token: str,
    db: Session = Depends(get_db),
) -> PublicUploadLinkInfo:
    """Get public upload link info (no auth)."""
    link = doc_service.get_upload_link_by_token(db, token)
    if not link:
        raise HTTPException(status_code=404, detail="Upload link not found")

    valid, error = doc_service.validate_upload_link(link)
    if not valid:
        raise HTTPException(status_code=410, detail=error)

    # Record link use
    doc_service.record_upload_link_use(db, link)
    db.commit()

    from sqlalchemy import select

    from app.models.compliance import ComplianceSchedule

    task_stmt = select(ComplianceTask).where(
        ComplianceTask.firm_id == link.firm_id, ComplianceTask.id == link.task_id
    )
    task = db.scalars(task_stmt).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Get the schedule to access the label
    schedule_stmt = select(ComplianceSchedule).where(
        ComplianceSchedule.firm_id == task.firm_id, ComplianceSchedule.id == task.schedule_id
    )
    schedule = db.scalars(schedule_stmt).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    firm_obj = db.get(Firm, link.firm_id)
    if not firm_obj:
        raise HTTPException(status_code=404, detail="Firm not found")

    # Get document requests for this task
    requests = doc_service.list_document_requests(db, link.firm_id, link.task_id)

    return PublicUploadLinkInfo(
        task_name=schedule.label,
        firm_name=firm_obj.name,
        expires_at=link.expires_at,
        requests=[
            PublicDocumentRequestInfo(
                id=r.id,
                position=r.position,
                name=r.name,
                description=r.description,
                required=r.required,
                status=r.status,
            )
            for r in requests
        ],
    )


@router.post(
    "/public/upload/{token}/upload-url",
    response_model=PublicUploadUrlResponse,
)
async def get_public_upload_url(
    token: str,
    data: PublicUploadRequest,
    db: Session = Depends(get_db),
) -> PublicUploadUrlResponse:
    """Get a pre-signed upload URL for public upload."""
    link = doc_service.get_upload_link_by_token(db, token)
    if not link:
        raise HTTPException(status_code=404, detail="Upload link not found")

    valid, error = doc_service.validate_upload_link(link)
    if not valid:
        raise HTTPException(status_code=410, detail=error)

    # Verify request belongs to this task
    req = doc_service.get_document_request(db, link.firm_id, data.request_id)
    if not req or req.task_id != link.task_id:
        raise HTTPException(status_code=404, detail="Document request not found")

    try:
        upload_url, storage_key, headers, expires_at = await doc_service.get_upload_url(
            db=db,
            firm_id=link.firm_id,
            request_id=data.request_id,
            filename=data.filename,
            content_type=data.content_type,
            size_bytes=data.size_bytes,
            uploaded_by_user_id=None,
            uploaded_via=UploadedVia.CLIENT_LINK,
        )
    except ValueError as e:
        # Validation errors should return 400, not found errors should return 404
        if "not found" in str(e).lower():
            raise HTTPException(status_code=404, detail=str(e)) from e
        raise HTTPException(status_code=400, detail=str(e)) from e

    # Record link use
    doc_service.record_upload_link_use(db, link)
    db.commit()

    return PublicUploadUrlResponse(
        upload_url=upload_url,
        storage_key=storage_key,
        headers=headers,
        expires_at=expires_at,
    )


@router.post(
    "/public/upload/{token}/confirm-upload",
    response_model=UploadedDocumentRead,
)
async def confirm_public_upload(
    token: str,
    db: Session = Depends(get_db),
    request_id: UUID = Form(...),  # noqa: B008
    storage_key: str = Form(...),  # noqa: B008
    filename: str = Form(...),  # noqa: B008
    content_type: str = Form(...),  # noqa: B008
    size_bytes: int = Form(...),  # noqa: B008
) -> UploadedDocument:
    """Confirm a public file upload."""
    link = doc_service.get_upload_link_by_token(db, token)
    if not link:
        raise HTTPException(status_code=404, detail="Upload link not found")

    valid, error = doc_service.validate_upload_link(link)
    if not valid:
        raise HTTPException(status_code=410, detail=error)

    # Verify request belongs to this task
    req = doc_service.get_document_request(db, link.firm_id, request_id)
    if not req or req.task_id != link.task_id:
        raise HTTPException(status_code=404, detail="Document request not found")

    try:
        uploaded = await doc_service.confirm_upload(
            db=db,
            firm_id=link.firm_id,
            request_id=request_id,
            storage_key=storage_key,
            filename=filename,
            content_type=content_type,
            size_bytes=size_bytes,
            uploaded_by_user_id=None,
            uploaded_via=UploadedVia.CLIENT_LINK,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    # Record link use
    doc_service.record_upload_link_use(db, link)
    db.commit()

    return uploaded


# ===== Metrics Routes =====


@router.get("/missing-counts", response_model=list[MissingCountsResponse])
def get_missing_counts(
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> list[MissingCountsResponse]:
    """Get missing document counts per task."""
    results = doc_service.get_missing_counts(db, ctx.firm_id)
    return [
        MissingCountsResponse(
            task_id=r["task_id"],
            missing_count=r["missing_count"],
            total_requests=r["total_requests"],
        )
        for r in results
    ]


@router.get("/document-metrics", response_model=DocumentMetricsResponse)
def get_document_metrics(
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> DocumentMetricsResponse:
    """Get aggregated document metrics for dashboard."""
    metrics = doc_service.get_document_metrics(db, ctx.firm_id)
    return DocumentMetricsResponse(**metrics)
