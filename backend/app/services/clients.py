"""Client use cases. They flush but never commit; the route commits at the end of the request."""

import uuid

from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.models import Client
from app.repositories import clients as repo
from app.schemas.client import ClientCreate, ClientUpdate


class ClientNotFound(Exception):
    pass


class InvalidAssignee(Exception):
    pass


class ClientArchived(Exception):
    pass


def _check_assignee(db: Session, firm_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    if user_id is not None and not repo.active_user_in_firm(db, firm_id, user_id):
        raise InvalidAssignee


def get_or_404(db: Session, firm_id: uuid.UUID, client_id: uuid.UUID) -> Client:
    client = repo.get_client(db, firm_id, client_id)
    if client is None:  # same answer for "does not exist" and "belongs to another firm"
        raise ClientNotFound
    return client


def create_client(db: Session, firm_id: uuid.UUID, data: ClientCreate) -> Client:
    _check_assignee(db, firm_id, data.assigned_user_id)
    client = Client(firm_id=firm_id, **data.model_dump())
    db.add(client)
    db.flush()
    return client


def update_client(
    db: Session, firm_id: uuid.UUID, client_id: uuid.UUID, data: ClientUpdate
) -> Client:
    client = get_or_404(db, firm_id, client_id)
    if client.archived_at is not None:
        raise ClientArchived
    changes = data.model_dump(exclude_unset=True)
    if "assigned_user_id" in changes:
        _check_assignee(db, firm_id, changes["assigned_user_id"])
    for field, value in changes.items():
        setattr(client, field, value)
    db.flush()
    return client


def archive_client(db: Session, firm_id: uuid.UUID, client_id: uuid.UUID) -> Client:
    client = get_or_404(db, firm_id, client_id)
    if client.archived_at is None:
        client.archived_at = utcnow()
        db.flush()
    return client


def restore_client(db: Session, firm_id: uuid.UUID, client_id: uuid.UUID) -> Client:
    client = get_or_404(db, firm_id, client_id)
    if client.archived_at is not None:
        client.archived_at = None
        db.flush()
    return client
