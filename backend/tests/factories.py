"""Tiny helpers for building rows in tests. Synthetic data only."""

from sqlalchemy.orm import Session

from app.models import Client, ClientType, Firm, Role, User

# Not a real argon2 hash: DB-constraint tests don't need the cost of hashing.
FAKE_HASH = "$argon2id$v=19$m=65536,t=3,p=4$ZmFrZXNhbHQ$ZmFrZWhhc2g"


def make_firm(session: Session, name: str = "Demo & Associates") -> Firm:
    firm = Firm(name=name)
    session.add(firm)
    session.flush()
    return firm


def make_user(
    session: Session,
    firm: Firm,
    email: str = "staff@example.test",
    role: str = Role.STAFF,
) -> User:
    user = User(
        firm_id=firm.id, email=email, full_name="Demo User", password_hash=FAKE_HASH, role=role
    )
    session.add(user)
    session.flush()
    return user


def make_client(
    session: Session,
    firm: Firm,
    name: str = "Acme Traders",
    client_type: str = ClientType.PROPRIETORSHIP,
    **fields: object,
) -> Client:
    client = Client(firm_id=firm.id, name=name, client_type=client_type, **fields)
    session.add(client)
    session.flush()
    return client
