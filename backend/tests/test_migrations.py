from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect

from alembic import command
from app.db.base import Base
from tests.conftest import alembic_config


def test_models_and_migrations_have_not_drifted(engine: Engine) -> None:
    """If this fails, a model changed without a matching Alembic migration."""
    with engine.connect() as conn:
        context = MigrationContext.configure(
            conn, opts={"compare_type": True, "compare_server_default": True}
        )
        assert compare_metadata(context, Base.metadata) == []


def test_downgrade_to_base_and_upgrade_again_round_trips(engine: Engine) -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    assert not inspect(engine).has_table("users")
    assert not inspect(engine).has_table("firms")
    assert not inspect(engine).has_table("sessions")
    command.upgrade(cfg, "head")
    assert inspect(engine).has_table("users")
    assert inspect(engine).has_table("firms")
    assert inspect(engine).has_table("sessions")
    assert inspect(engine).has_table("login_failures")
