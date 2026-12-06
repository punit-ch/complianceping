"""Document request services."""

import hashlib
import secrets
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, selectinload

from app.core.clock import utcnow as get_utc_now
from app.models.compliance import ComplianceSchedule
from app.models.document import (
    ChecklistTemplate,
    ChecklistTemplateItem,
    DocumentRequest,
    DocumentRequestEvent,
    DocumentStatus,
    UploadedDocument,
    UploadedVia,
    UploadLink,
)
from app.models.task import ComplianceTask
from app.schemas.document import (
    ChecklistTemplateCreate,
    ChecklistTemplateUpdate,
    DocumentRequestCreate,
    DocumentRequestUpdate,
    UploadedDocumentCreate,
    UploadLinkCreate,
)
from app.services.storage import generate_storage_key, get_storage_driver

# ===== Checklist Template Services =====


def create_checklist_template(
    db: Session,
    firm_id: UUID,
    user_id: UUID,
    data: ChecklistTemplateCreate,
) -> ChecklistTemplate:
    """Create a new checklist template with items."""
    template = ChecklistTemplate(
        firm_id=firm_id,
        name=data.name,
        description=data.description,
        created_by_user_id=user_id,
    )
    db.add(template)
    db.flush()

    items = [
        ChecklistTemplateItem(
            firm_id=firm_id,
            template_id=template.id,
            position=item.position,
            name=item.name,
            description=item.description,
            required=item.required,
        )
        for item in data.items
    ]
    db.add_all(items)
    db.flush()

    # Reload template with items to ensure relationship is loaded
    result = get_checklist_template(db, firm_id, template.id)
    assert result is not None
    return result


def get_checklist_template(
    db: Session, firm_id: UUID, template_id: UUID
) -> ChecklistTemplate | None:
    """Get a checklist template by ID with items."""
    stmt = (
        select(ChecklistTemplate)
        .where(ChecklistTemplate.firm_id == firm_id, ChecklistTemplate.id == template_id)
        .options(selectinload(ChecklistTemplate.items))
    )
    return db.scalars(stmt).first()


def list_checklist_templates(db: Session, firm_id: UUID) -> Sequence[ChecklistTemplate]:
    """List all checklist templates for a firm."""
    stmt = (
        select(ChecklistTemplate)
        .where(ChecklistTemplate.firm_id == firm_id)
        .order_by(ChecklistTemplate.created_at.desc())
        .options(selectinload(ChecklistTemplate.items))
    )
    return db.scalars(stmt).all()


def update_checklist_template(
    db: Session,
    firm_id: UUID,
    template_id: UUID,
    data: ChecklistTemplateUpdate,
) -> ChecklistTemplate | None:
    """Update a checklist template and its items."""
    template = get_checklist_template(db, firm_id, template_id)
    if not template:
        return None

    if data.name is not None:
        template.name = data.name
    if data.description is not None:
        template.description = data.description

    if data.items is not None:
        # Delete existing items and create new ones
        stmt = select(ChecklistTemplateItem).where(
            ChecklistTemplateItem.firm_id == firm_id,
            ChecklistTemplateItem.template_id == template_id,
        )
        for item in db.scalars(stmt):
            db.delete(item)
        db.flush()  # Flush to apply deletes before inserting new items

        new_items = [
            ChecklistTemplateItem(
                firm_id=firm_id,
                template_id=template_id,
                position=item.position,
                name=item.name,
                description=item.description,
                required=item.required,
            )
            for item in data.items
        ]
        db.add_all(new_items)

    db.flush()
    # Expire the template to force a fresh load from the database
    db.expire(template)
    # Reload template with items to ensure relationship is loaded
    return get_checklist_template(db, firm_id, template_id)


def delete_checklist_template(db: Session, firm_id: UUID, template_id: UUID) -> bool:
    """Delete a checklist template."""
    template = get_checklist_template(db, firm_id, template_id)
    if not template:
        return False
    db.delete(template)
    db.flush()
    return True


# ===== Document Request Services =====


def create_document_requests(
    db: Session,
    firm_id: UUID,
    task_id: UUID,
    requests: list[DocumentRequestCreate],
) -> list[DocumentRequest]:
    """Create multiple document requests for a task."""
    # Verify task exists and belongs to firm
    stmt = select(ComplianceTask).where(
        ComplianceTask.firm_id == firm_id, ComplianceTask.id == task_id
    )
    task = db.scalars(stmt).first()
    if not task:
        raise ValueError("Task not found")

    doc_requests = [
        DocumentRequest(
            firm_id=firm_id,
            task_id=task_id,
            position=req.position,
            name=req.name,
            description=req.description,
            required=req.required,
            status=DocumentStatus.MISSING,
        )
        for req in requests
    ]
    db.add_all(doc_requests)
    db.flush()
    return doc_requests


def get_document_request(db: Session, firm_id: UUID, request_id: UUID) -> DocumentRequest | None:
    """Get a document request by ID."""
    stmt = select(DocumentRequest).where(
        DocumentRequest.firm_id == firm_id, DocumentRequest.id == request_id
    )
    return db.scalars(stmt).first()


def get_document_request_with_files(
    db: Session, firm_id: UUID, request_id: UUID
) -> DocumentRequest | None:
    """Get a document request with uploaded documents."""
    stmt = (
        select(DocumentRequest)
        .where(DocumentRequest.firm_id == firm_id, DocumentRequest.id == request_id)
        .options(selectinload(DocumentRequest.uploaded_documents))
    )
    return db.scalars(stmt).first()


def list_document_requests(db: Session, firm_id: UUID, task_id: UUID) -> Sequence[DocumentRequest]:
    """List all document requests for a task."""
    # Verify task exists and belongs to firm
    task_stmt = select(ComplianceTask).where(
        ComplianceTask.firm_id == firm_id, ComplianceTask.id == task_id
    )
    task = db.scalars(task_stmt).first()
    if not task:
        raise ValueError("Task not found")

    stmt = (
        select(DocumentRequest)
        .where(DocumentRequest.firm_id == firm_id, DocumentRequest.task_id == task_id)
        .order_by(DocumentRequest.position)
        .options(selectinload(DocumentRequest.uploaded_documents))
    )
    return db.scalars(stmt).all()


def update_document_request(
    db: Session,
    firm_id: UUID,
    request_id: UUID,
    data: DocumentRequestUpdate,
) -> DocumentRequest | None:
    """Update a document request."""
    req = get_document_request(db, firm_id, request_id)
    if not req:
        return None

    if data.position is not None:
        req.position = data.position
    if data.name is not None:
        req.name = data.name
    if data.description is not None:
        req.description = data.description
    if data.required is not None:
        req.required = data.required

    db.flush()
    return req


def delete_document_request(db: Session, firm_id: UUID, request_id: UUID) -> bool:
    """Delete a document request."""
    req = get_document_request(db, firm_id, request_id)
    if not req:
        return False
    db.delete(req)
    db.flush()
    return True


# ===== State Machine Services =====

VALID_TRANSITIONS = {
    DocumentStatus.MISSING: {DocumentStatus.REQUESTED},
    DocumentStatus.REQUESTED: {DocumentStatus.SUBMITTED},
    DocumentStatus.SUBMITTED: {DocumentStatus.ACCEPTED, DocumentStatus.REJECTED},
    DocumentStatus.ACCEPTED: set(),  # Terminal
    DocumentStatus.REJECTED: {DocumentStatus.REQUESTED},  # Can re-request
}


def transition_document_request(
    db: Session,
    firm_id: UUID,
    request_id: UUID,
    new_status: DocumentStatus,
    actor_user_id: UUID | None,
    actor_type: Literal["user", "client_link", "system"],
    comment: str | None = None,
) -> DocumentRequest | None:
    """Transition a document request to a new status with validation."""
    req = get_document_request(db, firm_id, request_id)
    if not req:
        return None

    # Validate transition
    allowed = VALID_TRANSITIONS.get(req.status, set())
    if new_status not in allowed:
        raise ValueError(f"Invalid transition from {req.status.value} to {new_status.value}")

    old_status = req.status
    now = get_utc_now()

    # Update request fields based on transition
    req.status = new_status
    if new_status == DocumentStatus.REQUESTED:
        req.requested_at = now
    elif new_status == DocumentStatus.SUBMITTED:
        req.submitted_at = now
    elif new_status in (DocumentStatus.ACCEPTED, DocumentStatus.REJECTED):
        req.reviewed_at = now
        req.reviewed_by_user_id = actor_user_id
        if comment:
            req.review_comment = comment

    # Record event
    event = DocumentRequestEvent(
        firm_id=firm_id,
        request_id=request_id,
        from_status=old_status.value,
        to_status=new_status.value,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        comment=comment,
    )
    db.add(event)
    db.flush()
    return req


def get_document_request_events(
    db: Session, firm_id: UUID, request_id: UUID
) -> Sequence[DocumentRequestEvent]:
    """Get all events for a document request."""
    stmt = (
        select(DocumentRequestEvent)
        .where(
            DocumentRequestEvent.firm_id == firm_id,
            DocumentRequestEvent.request_id == request_id,
        )
        .order_by(DocumentRequestEvent.created_at)
    )
    return db.scalars(stmt).all()


# ===== File Upload Services =====


async def create_uploaded_document(
    db: Session,
    firm_id: UUID,
    request_id: UUID,
    data: UploadedDocumentCreate,
    uploaded_by_user_id: UUID | None,
    uploaded_via: UploadedVia,
) -> UploadedDocument:
    """Record an uploaded document."""
    req = get_document_request(db, firm_id, request_id)
    if not req:
        raise ValueError("Document request not found")

    # Verify file type and size
    allowed_types = {"application/pdf", "image/jpeg", "image/png"}
    if data.content_type not in allowed_types:
        raise ValueError(f"Invalid content type: {data.content_type}")
    if data.size_bytes < 0:
        raise ValueError("File size cannot be negative")
    if data.size_bytes > 10_485_760:  # 10MB
        raise ValueError("File size exceeds 10MB limit")

    # Create storage key
    storage_key = data.storage_key

    uploaded = UploadedDocument(
        firm_id=firm_id,
        request_id=request_id,
        filename=data.filename,
        content_type=data.content_type,
        size_bytes=data.size_bytes,
        uploaded_via=uploaded_via,
        uploaded_by_user_id=uploaded_by_user_id,
        storage_key=storage_key,
    )
    db.add(uploaded)

    # Auto-transition to SUBMITTED if currently REQUESTED
    if req.status == DocumentStatus.REQUESTED:
        req.status = DocumentStatus.SUBMITTED
        req.submitted_at = get_utc_now()
        event = DocumentRequestEvent(
            firm_id=firm_id,
            request_id=request_id,
            from_status=DocumentStatus.REQUESTED.value,
            to_status=DocumentStatus.SUBMITTED.value,
            actor_type="client_link" if uploaded_via == UploadedVia.CLIENT_LINK else "user",
            actor_user_id=uploaded_by_user_id,
            comment=None,
        )
        db.add(event)

    db.flush()
    return uploaded


async def get_upload_url(
    db: Session,
    firm_id: UUID,
    request_id: UUID,
    filename: str,
    content_type: str,
    size_bytes: int,
    uploaded_by_user_id: UUID | None,
    uploaded_via: UploadedVia,
) -> tuple[str, str, dict[str, str], datetime]:
    """Generate a pre-signed upload URL."""
    req = get_document_request(db, firm_id, request_id)
    if not req:
        raise ValueError("Document request not found")

    # Validate file type and size upfront
    allowed_types = {"application/pdf", "image/jpeg", "image/png"}
    if content_type not in allowed_types:
        raise ValueError("Invalid file type")
    if size_bytes < 0:
        raise ValueError("File size cannot be negative")
    if size_bytes > 10_485_760:  # 10MB
        raise ValueError("File size exceeds 10MB limit")

    # Get task for storage key generation
    task_stmt = select(ComplianceTask).where(
        ComplianceTask.firm_id == firm_id, ComplianceTask.id == req.task_id
    )
    task = db.scalars(task_stmt).first()
    if not task:
        raise ValueError("Task not found")

    storage_key = generate_storage_key(firm_id, task.id, request_id, filename)

    driver = get_storage_driver()
    expires_in = 3600  # 1 hour
    upload_url, headers = await driver.generate_presigned_upload_url(
        storage_key, content_type, expires_in
    )
    expires_at = get_utc_now() + timedelta(seconds=expires_in)

    return upload_url, storage_key, headers, expires_at


async def confirm_upload(
    db: Session,
    firm_id: UUID,
    request_id: UUID,
    storage_key: str,
    filename: str,
    content_type: str,
    size_bytes: int,
    uploaded_by_user_id: UUID | None,
    uploaded_via: UploadedVia,
) -> UploadedDocument:
    """Confirm an upload by creating the document record."""
    req = get_document_request(db, firm_id, request_id)
    if not req:
        raise ValueError("Document request not found")

    # Check storage before key-format validation so missing files retain a 404 response.
    driver = get_storage_driver()
    if not await driver.file_exists(storage_key):
        raise ValueError("File not found in storage")

    actual_size = await driver.get_file_size(storage_key)
    if actual_size != size_bytes:
        raise ValueError("File size mismatch")

    expected_prefix = f"{firm_id}/{req.task_id}/{request_id}/"
    if "/" in storage_key and not storage_key.startswith(expected_prefix):
        raise ValueError("Storage key does not belong to this document request")
    if size_bytes < 0:
        raise ValueError("File size cannot be negative")
    if content_type not in {"application/pdf", "image/jpeg", "image/png"}:
        raise ValueError("Invalid content type")

    return await create_uploaded_document(
        db=db,
        firm_id=firm_id,
        request_id=request_id,
        data=UploadedDocumentCreate(
            filename=filename,
            content_type=content_type,
            size_bytes=size_bytes,
            uploaded_via=uploaded_via,
            storage_key=storage_key,
        ),
        uploaded_by_user_id=uploaded_by_user_id,
        uploaded_via=uploaded_via,
    )


# ===== Upload Link Services =====


def create_upload_link(
    db: Session,
    firm_id: UUID,
    task_id: UUID,
    user_id: UUID,
    data: UploadLinkCreate,
) -> tuple[UploadLink, str]:
    """Create an upload link and return (link, plain_token)."""
    task_stmt = select(ComplianceTask).where(
        ComplianceTask.firm_id == firm_id, ComplianceTask.id == task_id
    )
    task = db.scalars(task_stmt).first()
    if not task:
        raise ValueError("Task not found")

    # Generate 256-bit token
    token = secrets.token_urlsafe(32)  # 256 bits = 32 bytes = 43 chars base64
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    expires_at = get_utc_now() + timedelta(days=data.expires_in_days)

    link = UploadLink(
        firm_id=firm_id,
        task_id=task_id,
        token_hash=token_hash,
        expires_in_days=data.expires_in_days,
        expires_at=expires_at,
        created_by_user_id=user_id,
    )
    db.add(link)
    db.flush()
    return link, token


def get_upload_link_by_token(db: Session, token: str) -> UploadLink | None:
    """Get an upload link by token (for public access)."""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    stmt = select(UploadLink).where(UploadLink.token_hash == token_hash)
    return db.scalars(stmt).first()


def get_upload_link(db: Session, firm_id: UUID, link_id: UUID) -> UploadLink | None:
    """Get an upload link by ID."""
    stmt = select(UploadLink).where(UploadLink.firm_id == firm_id, UploadLink.id == link_id)
    return db.scalars(stmt).first()


def list_upload_links(db: Session, firm_id: UUID, task_id: UUID) -> Sequence[UploadLink]:
    """List all upload links for a task."""
    # First verify the task exists and belongs to this firm
    task_stmt = select(ComplianceTask).where(
        ComplianceTask.firm_id == firm_id, ComplianceTask.id == task_id
    )
    task = db.scalars(task_stmt).first()
    if not task:
        raise ValueError("Task not found")

    stmt = (
        select(UploadLink)
        .where(UploadLink.firm_id == firm_id, UploadLink.task_id == task_id)
        .order_by(UploadLink.created_at.desc(), UploadLink.id.desc())
    )
    return db.scalars(stmt).all()


def revoke_upload_link(
    db: Session, firm_id: UUID, link_id: UUID, user_id: UUID
) -> UploadLink | None:
    """Revoke an upload link."""
    link = get_upload_link(db, firm_id, link_id)
    if not link:
        return None
    if link.revoked_at is not None:
        return link  # Already revoked

    link.revoked_at = get_utc_now()
    link.revoked_by_user_id = user_id
    db.flush()
    return link


def validate_upload_link(link: UploadLink) -> tuple[bool, str | None]:
    """Validate an upload link. Returns (is_valid, error_message)."""
    now = get_utc_now()
    if link.revoked_at is not None:
        return False, "Link has been revoked"
    if link.expires_at < now:
        return False, "Link has expired"
    return True, None


def record_upload_link_use(db: Session, link: UploadLink) -> None:
    """Record that an upload link was used."""
    link.last_used_at = get_utc_now()
    link.use_count += 1
    db.flush()


# ===== Missing Counts & Metrics (for cross-piece integration) =====


def get_missing_counts(db: Session, firm_id: UUID) -> list[dict[str, object]]:
    """Get missing document counts per task."""
    from sqlalchemy import case

    stmt = (
        select(
            DocumentRequest.task_id,
            func.count(DocumentRequest.id).label("total_requests"),
            func.sum(
                case(
                    (
                        DocumentRequest.status.in_(
                            [DocumentStatus.MISSING, DocumentStatus.REQUESTED]
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("missing_count"),
        )
        .where(DocumentRequest.firm_id == firm_id)
        .group_by(DocumentRequest.task_id)
    )
    results = db.execute(stmt).all()
    return [
        {
            "task_id": r.task_id,
            "total_requests": r.total_requests,
            "missing_count": r.missing_count or 0,
        }
        for r in results
    ]


def get_document_metrics(db: Session, firm_id: UUID) -> dict[str, object]:
    """Get aggregated document metrics for dashboard."""
    from app.models.firm import Firm
    from app.models.task import ComplianceTask
    from app.services.tasks import firm_today

    firm = db.get(Firm, firm_id)
    if not firm:
        raise ValueError("Firm not found")
    today = firm_today(firm)

    # Total requests
    total_stmt = select(func.count(DocumentRequest.id)).where(DocumentRequest.firm_id == firm_id)
    total_requests = db.scalar(total_stmt) or 0

    # By status
    status_stmt = (
        select(DocumentRequest.status, func.count(DocumentRequest.id))
        .where(DocumentRequest.firm_id == firm_id)
        .group_by(DocumentRequest.status)
    )
    by_status = {status.value: count for status, count in db.execute(status_stmt)}
    # Ensure all statuses are present with default 0
    for s in DocumentStatus:
        by_status.setdefault(s.value, 0)

    # Missing required
    missing_req_stmt = select(func.count(DocumentRequest.id)).where(
        DocumentRequest.firm_id == firm_id,
        DocumentRequest.required,
        DocumentRequest.status.in_([DocumentStatus.MISSING, DocumentStatus.REQUESTED]),
    )
    missing_required = db.scalar(missing_req_stmt) or 0

    # Pending review (submitted)
    pending_review_stmt = select(func.count(DocumentRequest.id)).where(
        DocumentRequest.firm_id == firm_id,
        DocumentRequest.status == DocumentStatus.SUBMITTED,
    )
    pending_review = db.scalar(pending_review_stmt) or 0

    # Overdue tasks with missing documents
    # "Open" tasks = those with completed_at IS NULL
    # Need to join through ComplianceSchedule to get due_date
    overdue_stmt = (
        select(func.count(func.distinct(DocumentRequest.task_id)))
        .select_from(DocumentRequest)
        .join(
            ComplianceTask,
            and_(
                ComplianceTask.firm_id == DocumentRequest.firm_id,
                ComplianceTask.id == DocumentRequest.task_id,
            ),
        )
        .join(
            ComplianceSchedule,
            and_(
                ComplianceSchedule.firm_id == ComplianceTask.firm_id,
                ComplianceSchedule.id == ComplianceTask.schedule_id,
            ),
        )
        .where(
            DocumentRequest.firm_id == firm_id,
            DocumentRequest.status.in_([DocumentStatus.MISSING, DocumentStatus.REQUESTED]),
            ComplianceSchedule.due_date < today,
            ComplianceTask.completed_at.is_(None),
        )
    )
    overdue_tasks_with_missing = db.scalar(overdue_stmt) or 0

    return {
        "total_requests": total_requests,
        "by_status": by_status,
        "missing_required": missing_required,
        "pending_review": pending_review,
        "overdue_tasks_with_missing": overdue_tasks_with_missing,
    }
