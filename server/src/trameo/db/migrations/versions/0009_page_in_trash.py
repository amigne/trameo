"""Pages under a trashed ancestor (v0.3.5)

Revision: 0009_page_in_trash
Previous: 0008_scratchpad_and_links
Created: 2026-12-21

- `pages.in_trash` (#549): the page or one of its ancestors is in the trash. Only the
  trashed item carries `trashed_at`; search, reviews, tags, links and the graph read this
  flag instead of walking up the parents. Projected from the tree like the rest of the
  row, filled here for the existing pages.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_page_in_trash"
down_revision: str | None = "0008_scratchpad_and_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "pages",
        sa.Column("in_trash", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.execute(
        """
        WITH RECURSIVE trashed(id) AS (
          SELECT id FROM pages WHERE trashed_at IS NOT NULL
          UNION
          SELECT p.id FROM pages p JOIN trashed t ON p.parent_id = t.id
        )
        UPDATE pages SET in_trash = true WHERE id IN (SELECT id FROM trashed)
        """
    )


def downgrade() -> None:
    op.drop_column("pages", "in_trash")
