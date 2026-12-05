"""add document request position unique constraint

Revision ID: 69fa3d20323f
Revises: dbf0d5838113
Create Date: 2026-12-04 21:43:33.849844

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "69fa3d20323f"
down_revision: str | Sequence[str] | None = "6e490d83e2be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add unique constraint for document request position within a task
    op.create_unique_constraint(
        "uq_document_request_task_position",
        "document_requests",
        ["firm_id", "task_id", "position"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    pass
