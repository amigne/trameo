"""Activity of a journal day (#174)

Revision: 0008_activity
Previous: 0007_page_history
Created: 2026-12-08

- `ix_doc_updates_author_id_created_at`: the updates one account sent during a day.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_activity"
down_revision: str | None = "0007_page_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_doc_updates_author_id_created_at", "doc_updates", ["author_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_doc_updates_author_id_created_at", "doc_updates")
