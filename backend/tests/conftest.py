"""Test fixtures.

* Tests run against a real PostgreSQL database (never SQLite): the schema relies on
  Postgres features (gen_random_uuid, functional unique indexes, CHECK constraints).
* The schema is built by running the real Alembic migrations, so migrations are tested too.
* Each test runs inside a transaction that is rolled back, so tests stay isolated and fast.
"""

import os
from collections.abc import Iterator
from pathlib import Path

# Must be set before any application module reads settings.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://complianceping:complianceping@localhost:5432/complianceping_test",
)

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import Engine, create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from alembic import command  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from tests.tenancy import Tenants  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parent.parent


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    url = get_settings().database_url
    db_name = make_url(url).database or ""
    # Safety net: this fixture drops the whole schema, so refuse anything not clearly a test DB.
    if not db_name.endswith("_test"):
        pytest.exit(f"Refusing to run tests against non-test database '{db_name}'", returncode=2)
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config(), "head")
    yield eng
    eng.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    outer = connection.begin()
    # create_savepoint lets code under test call commit() without ending our outer transaction.
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    def _override() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def tenants(db_session: Session, client: TestClient) -> Tenants:
    """Two complete firms. Depends on `client` so the get_db override is active."""
    import secrets

    from tests.tenancy import build_tenant

    suffix = secrets.token_urlsafe(8)
    return Tenants(
        a=build_tenant(db_session, "A", suffix, client), b=build_tenant(db_session, "B", suffix, client)
    )
