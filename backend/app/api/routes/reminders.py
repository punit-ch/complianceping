"""API routes for reminders feature."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import AdminUser, CurrentUser
from app.db.session import get_db
from app.models import ComplianceTask, Reminder, ReminderRule, ReminderStatus
from app.schemas.client import Page
from app.schemas.reminder import (
    EmailMessage,
    EmailSendResult,
    ReminderCancel,
    ReminderClaimResult,
    ReminderListItem,
    ReminderRead,
    ReminderRetry,
    ReminderRuleCreate,
    ReminderRuleRead,
    ReminderRuleUpdate,
    RemindersGenerateRequest,
    RemindersGenerateResponse,
)
from app.services.email import send_email
from app.services.reminders import (
    ProcessRemindersResult,
    cancel_reminders_for_client,
    cancel_reminders_for_task,
    claim_due_reminders,
    generate_reminders_for_schedule,
    get_pending_reminders,
    process_due_reminders,
    retry_failed_reminder,
)

router = APIRouter(prefix="/reminders", tags=["reminders"])


# Reminder Rules CRUD
@router.post("/rules", response_model=ReminderRuleRead, status_code=status.HTTP_201_CREATED)
def create_reminder_rule(
    rule_in: ReminderRuleCreate,
    ctx: AdminUser,
    db: Session = Depends(get_db),
) -> ReminderRuleRead:
    """Create a new reminder rule."""
    rule = ReminderRule(
        firm_id=ctx.firm_id,
        compliance_type_id=rule_in.compliance_type_id,
        name=rule_in.name,
        description=rule_in.description,
        days_before_due=rule_in.days_before_due,
        is_active=rule_in.is_active,
        email_template_id=rule_in.email_template_id,
    )
    db.add(rule)
    db.flush()
    return ReminderRuleRead.model_validate(rule)


@router.get("/rules", response_model=list[ReminderRuleRead])
def list_reminder_rules(
    ctx: CurrentUser,
    db: Session = Depends(get_db),
    compliance_type_id: Annotated[UUID | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
) -> list[ReminderRuleRead]:
    """List reminder rules for the firm."""
    stmt = select(ReminderRule).where(ReminderRule.firm_id == ctx.firm_id)

    if compliance_type_id:
        stmt = stmt.where(ReminderRule.compliance_type_id == compliance_type_id)
    if is_active is not None:
        stmt = stmt.where(ReminderRule.is_active == is_active)

    stmt = stmt.order_by(ReminderRule.compliance_type_id, ReminderRule.days_before_due)
    return [ReminderRuleRead.model_validate(r) for r in db.execute(stmt).scalars().all()]


@router.get("/rules/{rule_id}", response_model=ReminderRuleRead)
def get_reminder_rule(
    rule_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> ReminderRuleRead:
    """Get a reminder rule by ID."""
    rule = db.execute(
        select(ReminderRule).where(ReminderRule.firm_id == ctx.firm_id, ReminderRule.id == rule_id)
    ).scalar_one_or_none()

    if not rule:
        raise HTTPException(status_code=404, detail="Reminder rule not found")

    return ReminderRuleRead.model_validate(rule)


@router.patch("/rules/{rule_id}", response_model=ReminderRuleRead)
def update_reminder_rule(
    rule_id: UUID,
    rule_in: ReminderRuleUpdate,
    ctx: AdminUser,
    db: Session = Depends(get_db),
) -> ReminderRuleRead:
    """Update a reminder rule."""
    rule = db.execute(
        select(ReminderRule).where(ReminderRule.firm_id == ctx.firm_id, ReminderRule.id == rule_id)
    ).scalar_one_or_none()

    if not rule:
        raise HTTPException(status_code=404, detail="Reminder rule not found")

    update_data = rule_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(rule, field, value)

    db.flush()
    return ReminderRuleRead.model_validate(rule)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder_rule(
    rule_id: UUID,
    ctx: AdminUser,
    db: Session = Depends(get_db),
) -> None:
    """Delete a reminder rule (only if no reminders reference it)."""
    rule = db.execute(
        select(ReminderRule).where(ReminderRule.firm_id == ctx.firm_id, ReminderRule.id == rule_id)
    ).scalar_one_or_none()

    if not rule:
        raise HTTPException(status_code=404, detail="Reminder rule not found")

    # Check if any reminders reference this rule
    count = (
        db.execute(
            select(func.count(Reminder.id)).where(
                Reminder.firm_id == ctx.firm_id, Reminder.rule_id == rule_id
            )
        ).scalar()
        or 0
    )

    if count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete rule: {count} reminder(s) reference it. Deactivate instead.",
        )

    db.delete(rule)
    db.flush()


# Reminder generation
@router.post("/generate", response_model=RemindersGenerateResponse)
def generate_reminders(
    request: RemindersGenerateRequest,
    ctx: AdminUser,
    db: Session = Depends(get_db),
) -> RemindersGenerateResponse:
    """
    Generate reminder rows for a schedule period.
    Idempotent: uses dedupe key to skip already-created reminders (REM-1).
    """
    created, skipped = generate_reminders_for_schedule(db, ctx.firm_id, request.schedule_id)
    db.commit()
    return RemindersGenerateResponse(created=created, skipped=skipped)


# Reminder list/read
@router.get("", response_model=Page[ReminderListItem])
def list_reminders(
    ctx: CurrentUser,
    db: Session = Depends(get_db),
    task_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[ReminderStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ReminderListItem]:
    """List reminders with optional filters."""
    from app.services.reminders import count_pending_reminders

    reminders = get_pending_reminders(db, ctx.firm_id, task_id, status, limit, offset)
    total = count_pending_reminders(db, ctx.firm_id, task_id, status)

    # Enrich with task/client/rule names
    items = []
    for r in reminders:
        task = db.get(ComplianceTask, r.task_id)
        rule = db.get(ReminderRule, r.rule_id)
        # ComplianceTask accesses compliance_type via schedule.compliance_type
        compliance_type_name = (
            task.schedule.compliance_type.name if task and task.schedule else None
        )
        items.append(
            ReminderListItem(
                **r.__dict__,
                task_name=compliance_type_name,
                client_name=task.client.name if task and task.client else None,
                rule_name=rule.name if rule else None,
            )
        )

    page = (offset // limit) + 1
    page_size = limit
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.get("/{reminder_id}", response_model=ReminderRead)
def get_reminder(
    reminder_id: UUID,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> ReminderRead:
    """Get a reminder by ID."""
    reminder = db.execute(
        select(Reminder).where(Reminder.firm_id == ctx.firm_id, Reminder.id == reminder_id)
    ).scalar_one_or_none()

    if not reminder:
        raise HTTPException(status_code=404, detail="Reminder not found")

    return ReminderRead.model_validate(reminder)


# Reminder actions
@router.post("/{reminder_id}/retry", response_model=ReminderRead)
def retry_reminder(
    reminder_id: UUID,
    _: ReminderRetry,
    ctx: AdminUser,
    db: Session = Depends(get_db),
) -> ReminderRead:
    """Retry a failed reminder (reset to pending)."""
    reminder = retry_failed_reminder(db, reminder_id, ctx.firm_id, ctx.user.id)
    if not reminder:
        raise HTTPException(status_code=404, detail="Failed reminder not found")

    db.commit()
    return ReminderRead.model_validate(reminder)


@router.post("/{reminder_id}/cancel", response_model=ReminderRead)
def cancel_reminder(
    reminder_id: UUID,
    cancel_in: ReminderCancel,
    ctx: CurrentUser,
    db: Session = Depends(get_db),
) -> ReminderRead:
    """Cancel a pending reminder."""
    from app.services.reminders import mark_reminder_cancelled

    reminder = db.execute(
        select(Reminder).where(
            Reminder.firm_id == ctx.firm_id,
            Reminder.id == reminder_id,
            Reminder.status.in_([ReminderStatus.PENDING, ReminderStatus.SENDING]),
        )
    ).scalar_one_or_none()

    if not reminder:
        raise HTTPException(status_code=404, detail="Pending reminder not found")

    mark_reminder_cancelled(db, reminder, ctx.user.id, cancel_in.reason or "Cancelled by user")
    db.commit()
    return ReminderRead.model_validate(reminder)


# Worker endpoint (called by scheduler)
@router.post("/process-due", response_model=ProcessRemindersResult)
def process_due_reminders_endpoint(
    ctx: AdminUser,
    db: Session = Depends(get_db),
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> ProcessRemindersResult:
    """
    Process due reminders for this firm.
    This endpoint is called by the APScheduler background job.
    """
    results = process_due_reminders(db, ctx.firm_id, limit)
    db.commit()
    return results


# Claim endpoint for workers (internal use)
@router.post("/claim", response_model=list[ReminderClaimResult])
def claim_reminders(
    ctx: AdminUser,
    db: Session = Depends(get_db),
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ReminderClaimResult]:
    """
    Claim due reminders for processing using FOR UPDATE SKIP LOCKED (REM-2).
    Internal endpoint for worker processes.
    """
    claimed = claim_due_reminders(db, ctx.firm_id, limit)
    db.commit()
    return claimed


# Test email endpoint
@router.post("/test-email", response_model=EmailSendResult)
def send_test_email(
    message: EmailMessage,
    ctx: AdminUser,
    db: Session = Depends(get_db),
) -> EmailSendResult:
    """Send a test email using the configured provider."""
    result = send_email(message.to, message.subject, message.html_body, message.text_body)
    return result


# Bulk actions
@router.post("/bulk-cancel/task/{task_id}", response_model=dict[str, int])
def bulk_cancel_task_reminders(
    task_id: UUID,
    cancel_in: ReminderCancel,
    ctx: AdminUser,
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Cancel all pending reminders for a task (called on task completion)."""
    reason = cancel_in.reason or "Task completed"
    count = cancel_reminders_for_task(db, ctx.firm_id, task_id, ctx.user.id, reason)
    db.commit()
    return {"cancelled": count}


@router.post("/bulk-cancel/client/{client_id}", response_model=dict[str, int])
def bulk_cancel_client_reminders(
    client_id: UUID,
    cancel_in: ReminderCancel,
    ctx: AdminUser,
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Cancel all pending reminders for a client's tasks (called on client pause/archive)."""
    reason = cancel_in.reason or "Client archived"
    count = cancel_reminders_for_client(db, ctx.firm_id, client_id, ctx.user.id, reason)
    db.commit()
    return {"cancelled": count}
