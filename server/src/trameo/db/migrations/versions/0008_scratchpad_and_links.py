"""Scratchpad notes and links between pages (v0.3.0)

Revision: 0008_scratchpad_and_links
Previous: 0007_notifications_automations
Created: 2026-12-20 (0008_scratchpad and 0009_page_links, squashed before release 0.3.0)

- `pages.scratchpad_at` (#413): the reminder day of a scratchpad note (null for any other
  page), projected from the root document like `review_at`.
- `page_links` (#98, ADR 0056): the links between pages read from the documents (content
  links with the text around them, relation values), one set per document read (its
  *origin*: a page, or a workspace for its root document). A projection: filled by the
  server from the documents, at startup for the existing pages.
- `page_link_origins`: the documents whose links were read, so the catch-up reads only
  the others.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_scratchpad_and_links"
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

    op.create_table(
        "page_links",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("origin_id", sa.Uuid(), nullable=False),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_page_id", sa.Uuid(), nullable=False),
        sa.Column("target_page_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint("kind IN ('content', 'relation')", name="kind_known"),
    )
    op.create_index("ix_page_links_origin_id", "page_links", ["origin_id"])
    op.create_index("ix_page_links_source_page_id", "page_links", ["source_page_id"])
    op.create_index("ix_page_links_target_page_id", "page_links", ["target_page_id"])
    op.create_index("ix_page_links_workspace_id", "page_links", ["workspace_id"])
    op.create_table(
        "page_link_origins",
        sa.Column("origin_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "projected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_page_link_origins_workspace_id", "page_link_origins", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("page_link_origins")
    op.drop_table("page_links")
    op.drop_index("ix_pages_scratchpad_at", table_name="pages")
    op.drop_column("pages", "scratchpad_at")
