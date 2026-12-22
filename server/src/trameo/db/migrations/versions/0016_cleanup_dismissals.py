"""Cleanup of a workspace (v0.4.0)

Revision: 0016_cleanup_dismissals
Previous: 0015_automation_managers
Created: 2026-12-21

- `cleanup_dismissals` (#114): the items of the cleanup view (duplicates, dead links,
  orphan pages) a member said are not clutter, by a key of the item.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016_cleanup_dismissals"
down_revision: str | None = "0015_automation_managers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cleanup_dismissals (
          workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
          key text NOT NULL,
          dismissed_by uuid,
          created_at timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (workspace_id, key)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE cleanup_dismissals")
