"""CSV import of clients.

Safety rules (each one is covered by a test):
  * dry run first: nothing is written unless the caller explicitly commits;
  * all-or-nothing on errors: a file with any invalid row imports nothing, so fixing the file
    and re-uploading cannot create duplicates;
  * rows whose email already exists in the firm (or appears twice in the file) are reported and
    skipped, never silently merged;
  * unknown columns (e.g. PAN, GSTIN) are ignored and *reported*, because we do not store them;
  * row numbers match what the user sees in Excel (header = row 1).
"""

import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from typing import Literal

from pydantic import ValidationError
from pydantic_core import ErrorDetails
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Client, ClientType, User
from app.schemas.client import ClientCreate
from app.services.audit import record_audit
from app.services.auth import normalise_email

MAX_ROWS = 5000
MAX_REPORTED_ISSUES = 200

# Normalised header text -> field. Headers are lower-cased with punctuation collapsed to spaces.
HEADER_ALIASES: dict[str, str] = {
    "name": "name",
    "client name": "name",
    "client": "name",
    "party name": "name",
    "name of client": "name",
    "type": "client_type",
    "client type": "client_type",
    "category": "client_type",
    "entity type": "client_type",
    "email": "email",
    "email id": "email",
    "e mail": "email",
    "email address": "email",
    "mail": "email",
    "phone": "phone",
    "phone number": "phone",
    "mobile": "phone",
    "mobile no": "phone",
    "mobile number": "phone",
    "contact": "phone",
    "contact number": "phone",
    "notes": "notes",
    "note": "notes",
    "remarks": "notes",
    "remark": "notes",
    "assigned to": "assigned_to",
    "assignee": "assigned_to",
    "assigned user": "assigned_to",
    "assigned email": "assigned_to",
    "handled by": "assigned_to",
}

TYPE_ALIASES: dict[str, ClientType] = {
    "individual": ClientType.INDIVIDUAL,
    "person": ClientType.INDIVIDUAL,
    "salaried": ClientType.INDIVIDUAL,
    "huf": ClientType.HUF,
    "hindu undivided family": ClientType.HUF,
    "proprietorship": ClientType.PROPRIETORSHIP,
    "proprietor": ClientType.PROPRIETORSHIP,
    "sole proprietorship": ClientType.PROPRIETORSHIP,
    "sole proprietor": ClientType.PROPRIETORSHIP,
    "proprietary": ClientType.PROPRIETORSHIP,
    "prop": ClientType.PROPRIETORSHIP,
    "partnership": ClientType.PARTNERSHIP,
    "partnership firm": ClientType.PARTNERSHIP,
    "firm": ClientType.PARTNERSHIP,
    "llp": ClientType.LLP,
    "limited liability partnership": ClientType.LLP,
    "company": ClientType.COMPANY,
    "pvt ltd": ClientType.COMPANY,
    "private limited": ClientType.COMPANY,
    "ltd": ClientType.COMPANY,
    "limited": ClientType.COMPANY,
    "private limited company": ClientType.COMPANY,
    "trust": ClientType.TRUST,
    "society": ClientType.TRUST,
    "ngo": ClientType.TRUST,
    "other": ClientType.OTHER,
    "others": ClientType.OTHER,
}


class ImportFileError(Exception):
    """The file as a whole cannot be used (empty, no header, missing required columns...)."""


@dataclass
class Issue:
    row: int
    kind: Literal["error", "duplicate"]
    column: str | None
    message: str


@dataclass
class ImportReport:
    dry_run: bool
    committed: bool = False
    total_rows: int = 0
    importable_rows: int = 0
    duplicate_rows: int = 0
    error_rows: int = 0
    imported: int = 0
    issues: list[Issue] = field(default_factory=list)
    issues_truncated: bool = False
    warnings: list[str] = field(default_factory=list)


def _normalise_header(text: str) -> str:
    return re.sub(r"[\s_\-./]+", " ", text.strip().lower()).strip()


def _detect_delimiter(text: str) -> str:
    first = next((line for line in text.splitlines() if line.strip()), "")
    counts = {d: first.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def _value(row: list[str], column_of: dict[str, int], field_name: str) -> str:
    idx = column_of.get(field_name)
    return row[idx].strip() if idx is not None and idx < len(row) else ""


def _friendly(err: ErrorDetails, field_name: str | None) -> str:
    """Turn pydantic's technical wording into something a spreadsheet user can act on."""
    kind = err["type"]
    if kind == "string_too_short" and field_name == "name":
        return "Name is required."
    if kind == "string_too_long":
        limit = (err.get("ctx") or {}).get("max_length")
        return f"Too long (maximum {limit} characters)."
    return err["msg"].removeprefix("Value error, ")


def import_clients(
    db: Session,
    firm_id: uuid.UUID,
    actor: User,
    csv_text: str,
    *,
    dry_run: bool,
) -> ImportReport:
    text = csv_text.lstrip("\ufeff")
    if not text.strip():
        raise ImportFileError("The file is empty.")

    report = ImportReport(dry_run=dry_run)
    if "\ufffd" in text:
        report.warnings.append(
            "Some characters could not be read (the file may not be UTF-8). "
            "In Excel, use “Save As → CSV UTF-8”."
        )

    reader = csv.reader(io.StringIO(text), delimiter=_detect_delimiter(text))
    try:
        header = next((row for row in reader if any(c.strip() for c in row)), None)
        if header is None:
            raise ImportFileError("The file has no header row.")

        column_of: dict[str, int] = {}
        label_of: dict[str, str] = {}
        ignored: list[str] = []
        for index, header_cell in enumerate(header):
            if not header_cell.strip():
                continue
            target = HEADER_ALIASES.get(_normalise_header(header_cell))
            if target is None:
                ignored.append(header_cell.strip())
            elif target in column_of:
                raise ImportFileError(
                    f"Column “{header_cell.strip()}” duplicates “{label_of[target]}”."
                )
            else:
                column_of[target] = index
                label_of[target] = header_cell.strip()
        missing = [f for f in ("name", "client_type") if f not in column_of]
        if missing:
            names = {"name": "Name", "client_type": "Type"}
            raise ImportFileError(
                "Missing required column(s): " + ", ".join(names[m] for m in missing) + "."
            )
        if ignored:
            report.warnings.append(
                "Ignored columns (not stored by CompliancePing): " + ", ".join(ignored) + "."
            )

        users_by_email = {
            normalise_email(u.email): u.id
            for u in db.scalars(
                select(User).where(User.firm_id == firm_id, User.is_active.is_(True))
            )
        }
        existing_emails = {
            e
            for e in db.scalars(
                select(func.lower(Client.email)).where(
                    Client.firm_id == firm_id, Client.email.is_not(None)
                )
            )
        }
        seen_in_file: set[str] = set()
        to_create: list[ClientCreate] = []

        def add_issue(
            row: int, kind: Literal["error", "duplicate"], column: str | None, message: str
        ) -> None:
            if len(report.issues) < MAX_REPORTED_ISSUES:
                report.issues.append(Issue(row, kind, column, message))
            else:
                report.issues_truncated = True

        record_number = reader.line_num  # physical spreadsheet-style row number (header included)
        for raw in reader:
            record_number = reader.line_num
            if not any(cell.strip() for cell in raw):
                continue  # blank line: skipped, but the numbering above still counts it
            report.total_rows += 1
            if report.total_rows > MAX_ROWS:
                raise ImportFileError(
                    f"The file has more than {MAX_ROWS} rows. Split it into smaller files."
                )

            row_errors: list[tuple[str | None, str]] = []
            if len(raw) > len(header) and any(c.strip() for c in raw[len(header) :]):
                row_errors.append((None, "This row has more values than the header has columns."))

            type_text = _value(raw, column_of, "client_type")
            client_type = TYPE_ALIASES.get(_normalise_header(type_text)) if type_text else None
            if type_text and client_type is None:
                valid = ", ".join(t.value for t in ClientType)
                row_errors.append(
                    (
                        label_of["client_type"],
                        f"Unknown client type “{type_text}”. Use one of: {valid}.",
                    )
                )
            elif not type_text:
                row_errors.append((label_of["client_type"], "Client type is required."))

            assignee_id: uuid.UUID | None = None
            assignee_text = _value(raw, column_of, "assigned_to")
            if assignee_text:
                assignee_id = users_by_email.get(normalise_email(assignee_text))
                if assignee_id is None:
                    row_errors.append(
                        (
                            label_of["assigned_to"],
                            f"No active team member with email “{assignee_text}”.",
                        )
                    )

            candidate: ClientCreate | None = None
            if client_type is not None:
                try:
                    candidate = ClientCreate.model_validate(
                        {
                            "name": _value(raw, column_of, "name"),
                            "client_type": client_type,
                            "email": _value(raw, column_of, "email") or None,
                            "phone": _value(raw, column_of, "phone") or None,
                            "notes": _value(raw, column_of, "notes") or None,
                            "assigned_user_id": assignee_id,
                        }
                    )
                except ValidationError as exc:
                    for err in exc.errors():
                        fld = str(err["loc"][0]) if err["loc"] else None
                        row_errors.append((label_of.get(fld or "", fld), _friendly(err, fld)))

            if row_errors:
                report.error_rows += 1
                for column, message in row_errors:
                    add_issue(record_number, "error", column, message)
                continue

            assert candidate is not None
            if candidate.email:
                if candidate.email in existing_emails:
                    report.duplicate_rows += 1
                    add_issue(
                        record_number,
                        "duplicate",
                        label_of.get("email"),
                        f"A client with email {candidate.email} already exists. Row skipped.",
                    )
                    continue
                if candidate.email in seen_in_file:
                    report.duplicate_rows += 1
                    add_issue(
                        record_number,
                        "duplicate",
                        label_of.get("email"),
                        f"Email {candidate.email} appears earlier in this file. Row skipped.",
                    )
                    continue
                seen_in_file.add(candidate.email)
            to_create.append(candidate)
    except csv.Error as exc:
        raise ImportFileError(f"Could not read the file as CSV: {exc}") from None

    if report.total_rows == 0:
        raise ImportFileError("The file has a header but no client rows.")

    report.importable_rows = len(to_create)
    if not dry_run and report.error_rows == 0:
        db.add_all(Client(firm_id=firm_id, **c.model_dump()) for c in to_create)
        db.flush()
        report.imported = len(to_create)
        report.committed = True
        record_audit(
            db,
            firm_id=firm_id,
            actor_user_id=actor.id,
            action="clients.imported",
            entity_type="client",
            details={
                "imported": report.imported,
                "duplicates_skipped": report.duplicate_rows,
                "total_rows": report.total_rows,
            },
        )
    return report
