"""Automations: definitions, runs, holds, and changes made by a run (#9, ADR 0038)

Revision: 0007_automations
Previous: 0006_notifications
Created: 2026-12-10

- `automations`: a trigger and steps per workspace, their author and state.
- `automation_runs`: the runs, resumable (cursor and variables), with their log.
- `automation_holds`: the instance administrator's switches (a workspace, or the instance).
- `doc_updates.automation_id`: the automation through which a change was made (history).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0007_automations"
down_revision: str | None = "0006_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "automations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("trigger", JSONB(), nullable=False),
        sa.Column("steps", JSONB(), nullable=False),
        sa.Column("offline_mode", sa.String(16), server_default="online", nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(16), server_default="active", nullable=False),
        sa.Column("suspended_reason", sa.String(32), nullable=True),
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_automations_workspace_id", "automations", ["workspace_id"])
    op.create_table(
        "automation_runs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("automation_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("trigger_type", sa.String(100), nullable=False),
        sa.Column("triggered_by", sa.Uuid(), nullable=True),
        sa.Column("acting_id", sa.Uuid(), nullable=False),
        sa.Column("device", sa.String(200), nullable=True),
        sa.Column("depth", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("parent_run_id", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column("definition", JSONB(), nullable=False),
        sa.Column("cursor", JSONB(), nullable=False),
        sa.Column("variables", JSONB(), nullable=False),
        sa.Column("log", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("spent_ms", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["automation_id"], ["automations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_automation_runs_automation_id_created_at",
        "automation_runs",
        ["automation_id", "created_at"],
    )
    op.create_index(
        "ix_automation_runs_due",
        "automation_runs",
        ["due_at"],
        postgresql_where=sa.text("state IN ('queued', 'running', 'waiting')"),
    )
    op.create_table(
        "automation_holds",
        sa.Column("scope", sa.String(64), nullable=False),
        sa.Column("held_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("scope"),
    )
    op.add_column("doc_updates", sa.Column("automation_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("doc_updates", "automation_id")
    op.drop_table("automation_holds")
    op.drop_index("ix_automation_runs_due", table_name="automation_runs")
    op.drop_index("ix_automation_runs_automation_id_created_at", table_name="automation_runs")
    op.drop_table("automation_runs")
    op.drop_index("ix_automations_workspace_id", table_name="automations")
    op.drop_table("automations")
