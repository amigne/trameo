"""AI guidelines of a workspace (v0.4.0)

Revision: 0010_ai_guidelines
Previous: 0009_page_in_trash
Created: 2026-12-21

- `ai_workspace_settings.guidelines_page_id` (#499): the page that tells AI how the
  workspace is organised, chosen by its owners; given to MCP clients and to Trameo's
  assistant. Emptied when the page is deleted for good.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_ai_guidelines"
down_revision: str | None = "0009_page_in_trash"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_workspace_settings",
        sa.Column("guidelines_page_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_ai_workspace_settings_guidelines_page_id_pages"),
        "ai_workspace_settings",
        "pages",
        ["guidelines_page_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_ai_workspace_settings_guidelines_page_id_pages"),
        "ai_workspace_settings",
        type_="foreignkey",
    )
    op.drop_column("ai_workspace_settings", "guidelines_page_id")
