"""Buttons and the automation they run (v0.4.3)

Revision: 0018_automation_buttons
Previous: 0017_conversation_local_only
Created: 2026-12-25

- `automation_buttons`: which automation a button may run, who chose it, and in which page.
  The buttons placed before are listed once, at the first start.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_automation_buttons"
down_revision: str | None = "0017_conversation_local_only"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "automation_buttons",
        sa.Column("automation_id", sa.Uuid(), nullable=False),
        sa.Column("block_id", sa.String(length=64), nullable=False),
        sa.Column("linked_by", sa.Uuid(), nullable=True),
        sa.Column("page_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["automation_id"], ["automations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("automation_id", "block_id"),
    )


def downgrade() -> None:
    op.drop_table("automation_buttons")
    op.execute("DELETE FROM automation_cursor WHERE name = 'buttons'")
