"""Review dates of pages (#113)

Revision: 0012_page_reviews
Previous: 0011_page_watches
Created: 2026-12-13

- `pages.review_at`, `pages.review_owner`: projected from the root document, for the
  reminders of reviews due.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_page_reviews"
down_revision: str | None = "0011_page_watches"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("pages", sa.Column("review_at", sa.Date(), nullable=True))
    op.add_column("pages", sa.Column("review_owner", sa.Uuid(), nullable=True))
    op.create_index(
        "ix_pages_review_at",
        "pages",
        ["review_at"],
        postgresql_where=sa.text("review_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_pages_review_at", table_name="pages")
    op.drop_column("pages", "review_owner")
    op.drop_column("pages", "review_at")
