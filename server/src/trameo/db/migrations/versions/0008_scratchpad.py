"""Scratchpad notes (v0.3.0)

Revision: 0008_scratchpad
Previous: 0007_notifications_automations
Created: 2026-12-17

- `pages.scratchpad_at` (#413): the reminder day of a scratchpad note (null for any other
  page), projected from the root document like `review_at`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_scratchpad"
down_revision: str | None = "0007_notifications_automations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("pages", sa.Column("scratchpad_at", sa.Date(), nullable=True))
    op.create_index(
        "ix_pages_scratchpad_at",
        "pages",
        ["scratchpad_at"],
        postgresql_where=sa.text("scratchpad_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_pages_scratchpad_at", table_name="pages")
    op.drop_column("pages", "scratchpad_at")
