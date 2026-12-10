"""Page triggers of automations: values before and after, durable dispatch (#247)

Revision: 0008_page_triggers
Previous: 0007_automations
Created: 2026-12-10

- `doc_updates.changes`: the properties an update changed (before, after) and the entries
  it created; `doc_updates.automation_run_id`: the run that made it.
- `automation_runs.source_key`: what started a run from a change (update, entry, field),
  unique, so that a change starts an automation once even if dispatched again.
- `automation_cursor`: how far the dispatcher has read the stored updates.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0008_page_triggers"
down_revision: str | None = "0007_automations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("doc_updates", sa.Column("automation_run_id", sa.Uuid(), nullable=True))
    op.add_column("doc_updates", sa.Column("changes", JSONB(), nullable=True))
    op.create_index(
        "ix_doc_updates_changes",
        "doc_updates",
        ["id"],
        postgresql_where=sa.text("changes IS NOT NULL"),
    )
    op.add_column("automation_runs", sa.Column("source_key", sa.String(200), nullable=True))
    op.create_index(
        "uq_automation_runs_source_key",
        "automation_runs",
        ["automation_id", "source_key"],
        unique=True,
        postgresql_where=sa.text("source_key IS NOT NULL"),
    )
    op.create_table(
        "automation_cursor",
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("name"),
    )


def downgrade() -> None:
    op.drop_table("automation_cursor")
    op.drop_index("uq_automation_runs_source_key", table_name="automation_runs")
    op.drop_column("automation_runs", "source_key")
    op.drop_index("ix_doc_updates_changes", table_name="doc_updates")
    op.drop_column("doc_updates", "changes")
    op.drop_column("doc_updates", "automation_run_id")
