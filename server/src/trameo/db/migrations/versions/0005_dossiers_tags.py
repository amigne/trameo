"""Dossiers et tags : type d'élément des pages, projection des tags

Révision : 0005
Précédente : 0004
Créée le : 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "pages",
        sa.Column("kind", sa.String(32), nullable=False, server_default=sa.text("'page'")),
    )
    # Projection du document racine, comme `pages` : ne fait pas autorité.
    op.create_table(
        "tags",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("color", sa.String(16), nullable=False),
    )
    op.create_index("ix_tags_workspace_id", "tags", ["workspace_id"])
    op.create_table(
        "page_tags",
        sa.Column(
            "page_id",
            sa.Uuid(),
            sa.ForeignKey("pages.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id",
            sa.Uuid(),
            sa.ForeignKey("tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_page_tags_tag_id", "page_tags", ["tag_id"])


def downgrade() -> None:
    op.drop_table("page_tags")
    op.drop_table("tags")
    op.drop_column("pages", "kind")
