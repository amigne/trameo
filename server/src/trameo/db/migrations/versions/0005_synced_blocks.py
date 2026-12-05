"""Synced blocks (ADR 0028)

Revision: 0005_synced_blocks
Previous: 0004_import_error_code
Created: 2026-12-05

- `page_search.synced_ids`: the synced contents a page shows, to find the other places
  a synced block is shown and to index again the pages that show a changed content;
- the content of every page is indexed again, to fill it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_synced_blocks"
down_revision: str | None = "0004_import_error_code"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "page_search",
        sa.Column(
            "synced_ids",
            postgresql.ARRAY(sa.Uuid()),
            nullable=False,
            server_default="{}",
        ),
    )
    op.create_index(
        "ix_page_search_synced_ids", "page_search", ["synced_ids"], postgresql_using="gin"
    )
    op.execute("UPDATE page_search SET body_indexed_at = NULL")


def downgrade() -> None:
    op.drop_index("ix_page_search_synced_ids", "page_search")
    op.drop_column("page_search", "synced_ids")
