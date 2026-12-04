"""Full-text search of pages (ADR 0021)

Revision: 0003_search
Previous: 0002_generation
Created: 2026-12-04

- `trameo_fr`: the French text search configuration, without accents;
- `trameo_fold(text)`: lower case without accents, immutable so it can be indexed;
- `page_search`: the text of each page (content, own properties and tags, database row
  values) and its `tsvector`, kept up to date by the API from the Yjs documents;
- a trigram index on the folded titles of `pages`, for titles typed approximately.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_search"
down_revision: str | None = "0002_generation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE TEXT SEARCH CONFIGURATION trameo_fr (COPY = pg_catalog.french)")
    op.execute(
        "ALTER TEXT SEARCH CONFIGURATION trameo_fr "
        "ALTER MAPPING FOR hword, hword_part, word WITH public.unaccent, french_stem"
    )
    op.execute(
        """
        CREATE FUNCTION trameo_fold(value text) RETURNS text
        LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
        RETURN lower(public.unaccent('public.unaccent'::regdictionary, value))
        """
    )
    op.create_table(
        "page_search",
        sa.Column(
            "page_id",
            sa.Uuid(),
            sa.ForeignKey("pages.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        # Text of the page content (its own document).
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        # Own properties and tags (root document of the workspace).
        sa.Column("props", sa.Text(), nullable=False, server_default=""),
        # Values of a database row (document of its database).
        sa.Column("row_props", sa.Text(), nullable=False, server_default=""),
        sa.Column("template", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("body_indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "tsv",
            sa.dialects.postgresql.TSVECTOR(),
            sa.Computed(
                "setweight(to_tsvector('trameo_fr'::regconfig, props || ' ' || row_props), 'B')"
                " || setweight(to_tsvector('trameo_fr'::regconfig, body), 'C')",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index("ix_page_search_tsv", "page_search", ["tsv"], postgresql_using="gin")
    op.execute(
        "CREATE INDEX ix_pages_title_trgm ON pages USING gin (trameo_fold(title) gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX ix_pages_title_trgm")
    op.drop_table("page_search")
    op.execute("DROP FUNCTION trameo_fold(text)")
    op.execute("DROP TEXT SEARCH CONFIGURATION trameo_fr")
