"""Client data access. Every function takes firm_id and filters on it: this layer is where
tenant isolation is enforced for reads, so a route can never forget to scope a query."""

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.models import Client, User


@dataclass(frozen=True)
class ClientFilters:
    search: str | None = None
    assigned_user_id: uuid.UUID | None = None
    client_type: str | None = None
    status: Literal["active", "archived", "all"] = "active"
    sort: Literal["name", "created_at"] = "name"
    order: Literal["asc", "desc"] = "asc"


def get_client(db: Session, firm_id: uuid.UUID, client_id: uuid.UUID) -> Client | None:
    return db.scalar(select(Client).where(Client.firm_id == firm_id, Client.id == client_id))


def _escape_like(term: str) -> str:
    # Treat %, _ and \ typed by the user literally instead of as SQL wildcards.
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filtered(
    firm_id: uuid.UUID, f: ClientFilters
) -> Select[Any]:  # Any: typing differs in SQLAlchemy 2.0/2.1
    stmt = select(Client).where(Client.firm_id == firm_id)
    if f.status == "active":
        stmt = stmt.where(Client.archived_at.is_(None))
    elif f.status == "archived":
        stmt = stmt.where(Client.archived_at.is_not(None))
    if f.client_type:
        stmt = stmt.where(Client.client_type == f.client_type)
    if f.assigned_user_id:
        stmt = stmt.where(Client.assigned_user_id == f.assigned_user_id)
    if f.search and f.search.strip():
        pattern = f"%{_escape_like(f.search.strip())}%"
        stmt = stmt.where(
            or_(
                Client.name.ilike(pattern, escape="\\"),
                Client.email.ilike(pattern, escape="\\"),
                Client.phone.ilike(pattern, escape="\\"),
            )
        )
    return stmt


def list_clients(
    db: Session, firm_id: uuid.UUID, f: ClientFilters, page: int, page_size: int
) -> tuple[list[Client], int]:
    base = _filtered(firm_id, f)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    column = Client.name if f.sort == "name" else Client.created_at
    ordering = column.asc() if f.order == "asc" else column.desc()
    # id as a tie-breaker keeps pages stable when sort values are equal.
    rows = db.scalars(
        base.order_by(ordering, Client.id).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return list(rows), total


def active_user_in_firm(db: Session, firm_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(User.id).where(
                User.firm_id == firm_id, User.id == user_id, User.is_active.is_(True)
            )
        )
        is not None
    )
