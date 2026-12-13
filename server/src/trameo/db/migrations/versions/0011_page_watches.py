"""Watched pages (#89)

Revision: 0011_page_watches
Previous: 0010_automation_hooks
Created: 2026-12-13

- `page_watches`: a page an account watches (with or without its subpages), or, without
  a page, a whole workspace.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_page_watches"
down_revision: str | None = "0010_automation_hooks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "page_watches",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page_id", sa.Uuid(), nullable=True),
        sa.Column("subpages", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "uq_page_watches_page",
        "page_watches",
        ["user_id", "page_id"],
        unique=True,
        postgresql_where=sa.text("page_id IS NOT NULL"),
    )
    op.create_index(
        "uq_page_watches_workspace",
        "page_watches",
        ["user_id", "workspace_id"],
        unique=True,
        postgresql_where=sa.text("page_id IS NULL"),
    )
    op.create_index("ix_page_watches_workspace_id", "page_watches", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("page_watches")
