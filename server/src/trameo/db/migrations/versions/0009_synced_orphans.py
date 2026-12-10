"""Synced contents no page shows any more (#35; ADR 0028)

Revision: 0009_synced_orphans
Previous: 0008_image_icons
Created: 2026-12-10

- `synced_orphans`: the synced contents of a workspace that no page shows any more (trash
  included, directly or through another synced content), since when. Kept up to date by
  the search indexer; a content orphaned for longer than the grace period is removed.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0009_synced_orphans"
down_revision: str | None = "0008_image_icons"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "synced_orphans",
        sa.Column("content_id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "orphaned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_synced_orphans_workspace_id", "synced_orphans", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_synced_orphans_workspace_id", "synced_orphans")
    op.drop_table("synced_orphans")
