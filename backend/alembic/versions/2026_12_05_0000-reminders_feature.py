"""add reminders and reminder_rules tables

Revision ID: 2026_12_05_0000
Revises: 69fa3d20323f
Create Date: 2026-12-05 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2026_12_05_0000"
down_revision: str | Sequence[str] | None = "69fa3d20323f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Create reminder_rules table
    op.create_table(
        "reminder_rules",
        sa.Column(
            "id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("firm_id", UUID(as_uuid=True), nullable=False),
        sa.Column("compliance_type_id", UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("days_before_due", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("email_template_id", UUID(as_uuid=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_reminder_rules"),
        sa.ForeignKeyConstraint(
            ["firm_id", "compliance_type_id"],
            ["compliance_types.firm_id", "compliance_types.id"],
            ondelete="CASCADE",
        ),
        # email_template_id column reserved for future email_templates feature
        # FK will be added when email_templates table is created
        sa.UniqueConstraint("firm_id", "id", name="uq_reminder_rules_firm_id_id"),
        sa.CheckConstraint(
            "name IS NOT NULL AND length(btrim(name)) >= 1",
            name="ck_reminder_rule_name_not_blank",
        ),
        sa.CheckConstraint(
            "days_before_due >= 0",
            name="ck_reminder_rule_days_before_due_nonneg",
        ),
    )
    op.create_index("ix_reminder_rules_firm_id", "reminder_rules", ["firm_id"])
    op.create_index(
        "ix_reminder_rules_compliance_type_id", "reminder_rules", ["compliance_type_id"]
    )

    # Create reminders table
    op.create_table(
        "reminders",
        sa.Column(
            "id", UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("firm_id", UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", UUID(as_uuid=True), nullable=False),
        sa.Column("rule_id", UUID(as_uuid=True), nullable=False),
        sa.Column("dedupe_key", sa.String(100), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "sending",
                "sent",
                "failed",
                "cancelled",
                name="reminder_status",
                native_enum=False,
            ),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sent_by_user_id", UUID(as_uuid=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_user_id", UUID(as_uuid=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_reminders"),
        sa.ForeignKeyConstraint(
            ["firm_id", "task_id"],
            ["compliance_tasks.firm_id", "compliance_tasks.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "rule_id"],
            ["reminder_rules.firm_id", "reminder_rules.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["firm_id", "last_sent_by_user_id"],
            ["users.firm_id", "users.id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("firm_id", "id", name="uq_reminders_firm_id_id"),
        sa.UniqueConstraint("firm_id", "dedupe_key", name="uq_reminders_dedupe_key"),
        sa.CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'cancelled')",
            name="ck_reminder_status",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_reminder_attempts_nonneg"),
        sa.CheckConstraint("max_attempts >= 1", name="ck_reminder_max_attempts_positive"),
    )
    op.create_index("ix_reminders_firm_id", "reminders", ["firm_id"])
    op.create_index("ix_reminders_task_id", "reminders", ["task_id"])
    op.create_index("ix_reminders_rule_id", "reminders", ["rule_id"])
    op.create_index("ix_reminders_scheduled_for", "reminders", ["scheduled_for"])
    op.create_index("ix_reminders_status_scheduled_for", "reminders", ["status", "scheduled_for"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_reminders_status_scheduled_for", table_name="reminders")
    op.drop_index("ix_reminders_scheduled_for", table_name="reminders")
    op.drop_index("ix_reminders_rule_id", table_name="reminders")
    op.drop_index("ix_reminders_task_id", table_name="reminders")
    op.drop_index("ix_reminders_firm_id", table_name="reminders")
    op.drop_table("reminders")

    op.drop_index("ix_reminder_rules_compliance_type_id", table_name="reminder_rules")
    op.drop_index("ix_reminder_rules_firm_id", table_name="reminder_rules")
    op.drop_table("reminder_rules")

    # Drop the enum type
    op.execute("DROP TYPE IF EXISTS reminder_status")
