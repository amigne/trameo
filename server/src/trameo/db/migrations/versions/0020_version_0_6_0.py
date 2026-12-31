"""Changes of the database of v0.6.0

Revision: 0020_version_0_6_0
Previous: 0019_reading_list
Created: 2026-12-31

- `workspaces.erasing_at` (#897): when the worker started to erase a deleted workspace for
  good; it can no longer be restored.
- `workspaces.default_page_width` (#1039): the width given to the new pages.
- `attachment_history_refs.granted` (#1070): the page has cited the file with a granted
  citation. It starts from the citations granted today.
- `page_translations` (#1017, ADR 0063): the translation of a page into a language, shared by
  its readers, or kept for one of them.
- `export_jobs.page_id`, `export_jobs.subpages` (#101, ADR 0064): the page or folder an HTML
  export holds, with what is under it or not; none for a whole workspace.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_version_0_6_0"
down_revision: str | None = "0019_reading_list"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workspaces", sa.Column("erasing_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "attachment_history_refs",
        sa.Column("granted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute(
        "UPDATE attachment_history_refs h SET granted = true FROM attachment_refs r"
        " WHERE r.attachment_id = h.attachment_id AND r.page_id = h.page_id AND r.granted"
    )
    op.add_column(
        "workspaces",
        sa.Column("default_page_width", sa.String(16), nullable=False, server_default="narrow"),
    )
    op.create_table(
        "page_translations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["page_id"], ["pages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "page_id",
            "language",
            "user_id",
            name="uq_page_translations_page_language_user",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_page_translations_user_id", "page_translations", ["user_id"])
    op.add_column("export_jobs", sa.Column("page_id", sa.Uuid(), nullable=True))
    op.add_column(
        "export_jobs",
        sa.Column("subpages", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("export_jobs", "subpages")
    op.drop_column("export_jobs", "page_id")
    op.drop_table("page_translations")
    op.drop_column("workspaces", "default_page_width")
    op.drop_column("attachment_history_refs", "granted")
    op.drop_column("workspaces", "erasing_at")
