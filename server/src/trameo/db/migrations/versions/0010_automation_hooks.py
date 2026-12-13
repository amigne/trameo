"""Incoming webhooks of automations (#215)

Revision: 0010_automation_hooks
Previous: 0009_page_triggers
Created: 2026-12-13

- `automations.hook_hash`: SHA-256 of the secret of the automation's URL, unique. The
  secret itself is shown once, when it is made, and never stored.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_automation_hooks"
down_revision: str | None = "0009_page_triggers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("automations", sa.Column("hook_hash", sa.String(64), nullable=True))
    op.create_index(
        "uq_automations_hook_hash",
        "automations",
        ["hook_hash"],
        unique=True,
        postgresql_where=sa.text("hook_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_automations_hook_hash", table_name="automations")
    op.drop_column("automations", "hook_hash")
