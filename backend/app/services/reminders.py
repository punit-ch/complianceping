"""Reminder service layer with worker claiming, retry logic, and cancellation."""

import logging
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, TypedDict
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.models import Client, ComplianceTask, Reminder, ReminderRule, ReminderStatus
from app.models.document import DocumentRequest, DocumentStatus
from app.schemas.reminder import EmailMessage, EmailSendResult, ReminderClaimResult
from app.services.audit import record_audit
from app.services.email import send_email

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


# Backoff schedule in minutes: 1, 5, 15, 60, 240, 720 (exponential with cap)
BACKOFF_MINUTES = [1, 5, 15, 60, 240, 720]


def _make_dedupe_key(task_id: UUID, rule_id: UUID, scheduled_for: date) -> str:
    """Create a unique dedupe key for a reminder."""
    return f"{task_id}:{rule_id}:{scheduled_for.isoformat()}"


def generate_reminders_for_schedule(
    db: Session,
    firm_id: UUID,
    schedule_id: UUID,
) -> tuple[int, int]:
    """
    Generate reminder rows for all applicable tasks in a schedule period.
    Returns (created_count, skipped_count).
    """
    # Get the compliance_type_id for this schedule
    from app.models.compliance import ComplianceSchedule

    compliance_type_id_subq = (
        select(ComplianceSchedule.compliance_type_id)
        .where(ComplianceSchedule.id == schedule_id)
        .scalar_subquery()
    )

    # Get active reminder rules for the schedule's compliance type
    rules = (
        db.execute(
            select(ReminderRule).where(
                ReminderRule.firm_id == firm_id,
                ReminderRule.compliance_type_id == compliance_type_id_subq,
                ReminderRule.is_active,
            )
        )
        .scalars()
        .all()
    )

    if not rules:
        return 0, 0

    # Get all active (not completed, not cancelled) tasks for this schedule
    # Also ensure the client is not archived
    tasks = (
        db.execute(
            select(ComplianceTask).where(
                ComplianceTask.firm_id == firm_id,
                ComplianceTask.schedule_id == schedule_id,
                ComplianceTask.completed_at.is_(None),
                ComplianceTask.cancelled_at.is_(None),
                ComplianceTask.client_id.in_(
                    select(Client.id).where(Client.firm_id == firm_id, Client.archived_at.is_(None))
                ),
            )
        )
        .scalars()
        .all()
    )

    if not tasks:
        return 0, 0

    created = 0
    skipped = 0

    for task in tasks:
        for rule in rules:
            # Calculate scheduled date based on rule (days_before_due)
            # We need the effective due date for this task
            effective_due = (
                task.due_date_override if task.due_date_override else task.schedule.due_date
            )
            scheduled_date = effective_due - timedelta(days=rule.days_before_due)

            dedupe_key = _make_dedupe_key(task.id, rule.id, scheduled_date)

            # Use INSERT ON CONFLICT DO NOTHING for idempotent creation (REM-1)
            scheduled_dt = datetime.combine(scheduled_date, datetime.min.time()).replace(
                tzinfo=utcnow().tzinfo
            )
            stmt = (
                pg_insert(Reminder)
                .values(
                    firm_id=firm_id,
                    task_id=task.id,
                    rule_id=rule.id,
                    dedupe_key=dedupe_key,
                    scheduled_for=scheduled_dt,
                    max_attempts=3,
                )
                .on_conflict_do_nothing(index_elements=["firm_id", "dedupe_key"])
            )

            result = db.execute(stmt)
            # rowcount is -1 if no rows affected, or positive integer
            rowcount = getattr(result, "rowcount", None)
            if rowcount is not None and rowcount > 0:
                created += 1
            else:
                skipped += 1

    db.flush()
    return created, skipped


def claim_due_reminders(db: Session, firm_id: UUID, limit: int = 100) -> list[ReminderClaimResult]:
    """
    Claim due reminders for processing using FOR UPDATE SKIP LOCKED (REM-2).
    Returns list of reminders claimed for sending.
    """
    now = utcnow()

    # Select pending reminders due for sending, lock them, and update status to 'sending'
    # We use a CTE with FOR UPDATE SKIP LOCKED to atomically claim reminders
    stmt = text("""
        WITH claimed AS (
            SELECT id, task_id, rule_id, scheduled_for
            FROM reminders
            WHERE firm_id = :firm_id
              AND status = 'pending'
              AND scheduled_for <= :now
            ORDER BY scheduled_for
            LIMIT :limit
            FOR UPDATE SKIP LOCKED
        )
        UPDATE reminders
        SET status = 'sending',
            attempts = attempts + 1,
            next_attempt_at = NULL
        FROM claimed
        WHERE reminders.id = claimed.id
        RETURNING reminders.id, reminders.task_id, reminders.rule_id,
                  reminders.scheduled_for,
                  (SELECT email_template_id
                   FROM reminder_rules
                   WHERE id = reminders.rule_id) AS email_template_id
    """)

    result = db.execute(stmt, {"firm_id": firm_id, "now": now, "limit": limit})
    db.flush()

    claimed = []
    for row in result:
        claimed.append(
            ReminderClaimResult(
                reminder_id=row.id,
                task_id=row.task_id,
                rule_id=row.rule_id,
                scheduled_for=row.scheduled_for,
                email_template_id=row.email_template_id,
            )
        )

    return claimed


def _build_reminder_email(db: Session, task: ComplianceTask, rule: ReminderRule) -> EmailMessage:
    """Build email message for a reminder."""
    # Get client and firm info
    client = task.client
    firm = client.firm

    # Calculate days until due
    effective_due = task.due_date_override if task.due_date_override else task.schedule.due_date
    days_until = (effective_due - utcnow().date()).days

    if days_until < 0:
        due_text = f"was due {abs(days_until)} day(s) ago"
    elif days_until == 0:
        due_text = "is due today"
    elif days_until == 1:
        due_text = "is due tomorrow"
    else:
        due_text = f"is due in {days_until} day(s)"

    # Get compliance type name via schedule relationship
    compliance_type_name = task.schedule.compliance_type.name

    subject = f"Reminder: {compliance_type_name} for {client.name} {due_text}"

    assigned_name = task.assigned_user.full_name if task.assigned_user else "Team Member"
    recipient_email = task.assigned_user.email if task.assigned_user else None
    # If no assigned user, find the firm's admin user
    if not recipient_email:
        from app.models.user import User

        admin_user = db.execute(
            select(User).where(User.firm_id == firm.id, User.role == "admin", User.is_active)
        ).scalar_one_or_none()
        recipient_email = admin_user.email if admin_user else "no-reply@complianceping.local"

    html_body = (
        "<html>\n"
        "<body>\n"
        f"    <p>Dear {assigned_name},</p>\n"
        f"    <p>This is a reminder that the <strong>{compliance_type_name}</strong> "
        f"compliance task for client <strong>{client.name}</strong> {due_text} "
        f"(due date: {effective_due.isoformat()}).</p>\n"
        f"    <p>Task: {compliance_type_name} - {task.schedule.period_key}</p>\n"
        "    <p>Please log in to CompliancePing to review and complete this task.</p>\n"
        "    <hr>\n"
        "    <p><small>This is an automated reminder from CompliancePing.</small></p>\n"
        "</body>\n"
        "</html>"
    )

    text_body = (
        f"Dear {assigned_name},\n\n"
        f"This is a reminder that the {compliance_type_name} compliance task "
        f"for client {client.name} {due_text} (due date: {effective_due.isoformat()}).\n\n"
        f"Task: {compliance_type_name} - {task.schedule.period_key}\n\n"
        "Please log in to CompliancePing to review and complete this task.\n\n"
        "---\n"
        "This is an automated reminder from CompliancePing."
    )

    return EmailMessage(
        to=recipient_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    )


def _build_missing_docs_email(
    db: Session,
    task: ComplianceTask,
    rule: ReminderRule,
    missing_requests: list[DocumentRequest],
) -> EmailMessage:
    """Build email for missing document reminder."""
    client = task.client
    firm = client.firm

    request_list = "\n".join(
        f"- {req.name} ({'required' if req.required else 'optional'})" for req in missing_requests
    )

    # Get compliance type name via schedule relationship
    compliance_type_name = task.schedule.compliance_type.name

    assigned_name = task.assigned_user.full_name if task.assigned_user else "Team Member"
    subject = f"Missing documents for {compliance_type_name} - {client.name}"

    # Get recipient email
    recipient_email = task.assigned_user.email if task.assigned_user else None
    if not recipient_email:
        from app.models.user import User

        admin_user = db.execute(
            select(User).where(User.firm_id == firm.id, User.role == "admin", User.is_active)
        ).scalar_one_or_none()
        recipient_email = admin_user.email if admin_user else "no-reply@complianceping.local"

    html_body = (
        "<html>\n"
        "<body>\n"
        f"    <p>Dear {assigned_name},</p>\n"
        f"    <p>The following documents are still missing for the "
        f"<strong>{compliance_type_name}</strong> task for client "
        f"<strong>{client.name}</strong>:</p>\n"
        f"    <pre>{request_list}</pre>\n"
        "    <p>Please follow up with the client or upload the documents.</p>\n"
        "    <hr>\n"
        "    <p><small>This is an automated reminder from CompliancePing.</small></p>\n"
        "</body>\n"
        "</html>"
    )

    text_body = (
        f"Dear {assigned_name},\n\n"
        f"The following documents are still missing for the "
        f"{compliance_type_name} task for client {client.name}:\n\n"
        f"{request_list}\n\n"
        "Please follow up with the client or upload the documents.\n\n"
        "---\n"
        "This is an automated reminder from CompliancePing."
    )

    return EmailMessage(
        to=recipient_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    )


def send_reminder(
    db: Session,
    reminder: Reminder,
    actor_user_id: UUID | None = None,
) -> EmailSendResult:
    """
    Send a reminder email. Implements retry logic with backoff (REM-3)
    and missing-document re-check at send time (REM-7).
    """
    # Load related objects
    task = db.get(ComplianceTask, reminder.task_id)
    rule = db.get(ReminderRule, reminder.rule_id)

    if not task or not rule:
        return EmailSendResult(
            success=False, error="Task or rule not found", is_permanent_failure=True
        )

    # Check if task is still active (not completed, not cancelled, client not archived)
    if task.completed_at or task.cancelled_at or (task.client and task.client.archived_at):
        mark_reminder_cancelled(
            db, reminder, actor_user_id, "Task completed, cancelled, or client archived"
        )
        return EmailSendResult(success=True, message_id="skipped-task-inactive")

    # REM-7: For missing-document reminders, re-check document state at send time
    is_doc_reminder = (
        rule.name.lower().find("document") != -1 or rule.name.lower().find("missing") != -1
    )
    if is_doc_reminder:
        missing_requests = list(
            db.execute(
                select(DocumentRequest).where(
                    DocumentRequest.firm_id == reminder.firm_id,
                    DocumentRequest.task_id == task.id,
                    DocumentRequest.status.in_([DocumentStatus.MISSING, DocumentStatus.REQUESTED]),
                    DocumentRequest.required,
                )
            )
            .scalars()
            .all()
        )

        if not missing_requests:
            # Nothing missing, skip this reminder
            mark_reminder_sent(db, reminder, actor_user_id)
            return EmailSendResult(success=True, message_id="skipped-no-missing-docs")

        email = _build_missing_docs_email(db, task, rule, missing_requests)
    else:
        email = _build_reminder_email(db, task, rule)

    # Send the email
    result = send_email(email.to, email.subject, email.html_body, email.text_body)

    if result.success:
        mark_reminder_sent(db, reminder, actor_user_id)
    else:
        handle_reminder_failure(
            db, reminder, result.error or "Unknown error", result.is_permanent_failure
        )

    return result


def mark_reminder_sent(db: Session, reminder: Reminder, actor_user_id: UUID | None = None) -> None:
    """Mark a reminder as sent."""
    reminder.status = ReminderStatus.SENT
    reminder.sent_at = utcnow()
    reminder.last_sent_by_user_id = actor_user_id
    reminder.next_attempt_at = None
    reminder.last_error = None
    db.flush()

    # Audit log
    record_audit(
        db,
        firm_id=reminder.firm_id,
        actor_user_id=actor_user_id,
        action="reminder_sent",
        entity_type="reminder",
        entity_id=reminder.id,
        details={"task_id": str(reminder.task_id), "rule_id": str(reminder.rule_id)},
        actor_type="system" if actor_user_id is None else "user",
    )


def handle_reminder_failure(
    db: Session,
    reminder: Reminder,
    error: str,
    is_permanent: bool,
) -> None:
    """Handle reminder send failure with backoff retry logic (REM-3)."""
    reminder.last_error = error
    reminder.status = ReminderStatus.PENDING  # Back to pending for retry

    if is_permanent or reminder.attempts >= reminder.max_attempts:
        # Mark as failed permanently
        reminder.status = ReminderStatus.FAILED
        reminder.next_attempt_at = None
        logger.warning(
            f"Reminder {reminder.id} marked failed after {reminder.attempts} attempts: {error}"
        )
    else:
        # Schedule retry with backoff
        backoff_idx = min(reminder.attempts - 1, len(BACKOFF_MINUTES) - 1)
        backoff_minutes = BACKOFF_MINUTES[backoff_idx]
        reminder.next_attempt_at = utcnow() + timedelta(minutes=backoff_minutes)
        logger.info(
            f"Reminder {reminder.id} scheduled for retry in {backoff_minutes} "
            f"minutes (attempt {reminder.attempts})"
        )

    db.flush()

    # Audit log
    record_audit(
        db,
        firm_id=reminder.firm_id,
        actor_user_id=None,
        action="reminder_failed",
        entity_type="reminder",
        entity_id=reminder.id,
        details={
            "task_id": str(reminder.task_id),
            "rule_id": str(reminder.rule_id),
            "attempts": reminder.attempts,
            "error": error,
            "is_permanent": is_permanent,
        },
        actor_type="system",
    )


def mark_reminder_cancelled(
    db: Session,
    reminder: Reminder,
    actor_user_id: UUID | None,
    reason: str,
) -> None:
    """Mark a reminder as cancelled (REM-5, REM-6)."""
    if reminder.status in (ReminderStatus.SENT, ReminderStatus.CANCELLED):
        return  # Already terminal state

    reminder.status = ReminderStatus.CANCELLED
    reminder.cancelled_at = utcnow()
    reminder.cancelled_by_user_id = actor_user_id
    reminder.next_attempt_at = None
    db.flush()

    record_audit(
        db,
        firm_id=reminder.firm_id,
        actor_user_id=actor_user_id,
        action="reminder_cancelled",
        entity_type="reminder",
        entity_id=reminder.id,
        details={
            "task_id": str(reminder.task_id),
            "rule_id": str(reminder.rule_id),
            "reason": reason,
        },
        actor_type="user" if actor_user_id else "system",
    )


def cancel_reminders_for_task(
    db: Session,
    firm_id: UUID,
    task_id: UUID,
    actor_user_id: UUID,
    reason: str,
) -> int:
    """Cancel all pending reminders for a task (REM-5)."""
    reminders = (
        db.execute(
            select(Reminder).where(
                Reminder.firm_id == firm_id,
                Reminder.task_id == task_id,
                Reminder.status.in_([ReminderStatus.PENDING, ReminderStatus.SENDING]),
            )
        )
        .scalars()
        .all()
    )

    count = 0
    for reminder in reminders:
        mark_reminder_cancelled(db, reminder, actor_user_id, reason)
        count += 1

    return count


def cancel_reminders_for_client(
    db: Session,
    firm_id: UUID,
    client_id: UUID,
    actor_user_id: UUID,
    reason: str,
) -> int:
    """Cancel all pending reminders for a client's tasks (REM-5)."""
    # Get all task IDs for this client
    task_ids = (
        db.execute(
            select(ComplianceTask.id).where(
                ComplianceTask.firm_id == firm_id,
                ComplianceTask.client_id == client_id,
            )
        )
        .scalars()
        .all()
    )

    if not task_ids:
        return 0

    count = 0
    for task_id in task_ids:
        count += cancel_reminders_for_task(db, firm_id, task_id, actor_user_id, reason)

    return count


def retry_failed_reminder(
    db: Session,
    reminder_id: UUID,
    firm_id: UUID,
    actor_user_id: UUID,
) -> Reminder | None:
    """Retry a failed reminder (reset attempts and status to pending)."""
    reminder = db.execute(
        select(Reminder).where(
            Reminder.firm_id == firm_id,
            Reminder.id == reminder_id,
            Reminder.status == ReminderStatus.FAILED,
        )
    ).scalar_one_or_none()

    if not reminder:
        return None

    reminder.status = ReminderStatus.PENDING
    reminder.attempts = 0
    reminder.last_error = None
    reminder.next_attempt_at = None
    db.flush()

    record_audit(
        db,
        firm_id=firm_id,
        actor_user_id=actor_user_id,
        action="reminder_retried",
        entity_type="reminder",
        entity_id=reminder.id,
        details={"task_id": str(reminder.task_id), "rule_id": str(reminder.rule_id)},
        actor_type="user",
    )

    return reminder


class ProcessRemindersResult(TypedDict):
    sent: int
    failed: int
    skipped: int
    errors: list[str]


def process_due_reminders(db: Session, firm_id: UUID, limit: int = 100) -> ProcessRemindersResult:
    """
    Process all due reminders for a firm.
    This is called by the scheduler/worker.
    """
    claimed = claim_due_reminders(db, firm_id, limit)
    results: ProcessRemindersResult = {"sent": 0, "failed": 0, "skipped": 0, "errors": []}

    for claim in claimed:
        reminder = db.get(Reminder, claim.reminder_id)
        if not reminder:
            continue

        # Double-check the reminder is still in 'sending' state (not cancelled by another process)
        if reminder.status != ReminderStatus.SENDING:
            results["skipped"] += 1
            continue

        result = send_reminder(db, reminder)
        if result.success:
            results["sent"] += 1
        else:
            results["failed"] += 1
            if result.error:
                results["errors"].append(f"Reminder {claim.reminder_id}: {result.error}")

    return results


def get_pending_reminders(
    db: Session,
    firm_id: UUID,
    task_id: UUID | None = None,
    status: ReminderStatus | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Reminder]:
    """Get pending reminders with optional filters."""
    stmt = select(Reminder).where(Reminder.firm_id == firm_id)

    if task_id:
        stmt = stmt.where(Reminder.task_id == task_id)
    if status:
        stmt = stmt.where(Reminder.status == status)

    stmt = stmt.order_by(Reminder.scheduled_for).limit(limit).offset(offset)
    return list(db.execute(stmt).scalars().all())


def count_pending_reminders(
    db: Session,
    firm_id: UUID,
    task_id: UUID | None = None,
    status: ReminderStatus | None = None,
) -> int:
    """Count pending reminders with optional filters."""
    stmt = select(func.count(Reminder.id)).where(Reminder.firm_id == firm_id)

    if task_id:
        stmt = stmt.where(Reminder.task_id == task_id)
    if status:
        stmt = stmt.where(Reminder.status == status)

    return db.execute(stmt).scalar() or 0
