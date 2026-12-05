"""Search, exports and administration (ADR 0021, 0027, 0028, 0029; #39, #42)

Revision: 0003_search_and_admin
Previous: 0002_generation
Created: 2026-12-05

Squashes the revisions 0003_search to 0008_deleted_workspaces, written before they reached
a production server; `trameo.db.migrate` takes over a database at 0008_deleted_workspaces.

- `trameo_fr`: the French text search configuration, without accents;
- `trameo_fold(text)`: lower case without accents, immutable so it can be indexed;
- `page_search`: the text of each page (content, own properties and tags, database row
  values) and its `tsvector`, kept up to date by the API from the Yjs documents;
  `synced_ids` holds the synced contents a page shows, to find the other places a synced
  block is shown and to index again the pages that show a changed content;
- a trigram index on the folded titles of `pages`, for titles typed approximately;
- `import_jobs.error_code` and `import_jobs.error_params`: the stable code of a failed
  import and the values its message names, translated by the client; `error` keeps the
  English message;
- `export_jobs`: status and progress of each Markdown export, prepared by the worker;
- `users.disabled_at`: set while an administrator has disabled the account; it can then
  neither sign in nor use an open session;
- `workspaces.deleted_at`: set when an owner deletes the workspace. Its members lose access
  at once; an administrator may restore it until it is erased for good, after a delay.
  `workspaces.deleted_by`: the account that deleted it, if it still exists.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_search_and_admin"
down_revision: str | None = "0002_generation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Full-text search.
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
            postgresql.TSVECTOR(),
            sa.Computed(
                "setweight(to_tsvector('trameo_fr'::regconfig, props || ' ' || row_props), 'B')"
                " || setweight(to_tsvector('trameo_fr'::regconfig, body), 'C')",
                persisted=True,
            ),
            nullable=False,
        ),
        # Synced contents the page shows.
        sa.Column(
            "synced_ids",
            postgresql.ARRAY(sa.Uuid()),
            nullable=False,
            server_default="{}",
        ),
    )
    op.create_index("ix_page_search_tsv", "page_search", ["tsv"], postgresql_using="gin")
    op.execute(
        "CREATE INDEX ix_pages_title_trgm ON pages USING gin (trameo_fold(title) gin_trgm_ops)"
    )
    op.create_index(
        "ix_page_search_synced_ids", "page_search", ["synced_ids"], postgresql_using="gin"
    )

    # Import errors with a code.
    op.add_column("import_jobs", sa.Column("error_code", sa.String(64), nullable=True))
    op.add_column(
        "import_jobs",
        sa.Column("error_params", postgresql.JSONB(), nullable=False, server_default="{}"),
    )

    # Workspace Markdown exports.
    op.create_table(
        "export_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("done", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_export_jobs_workspace_id", "export_jobs", ["workspace_id"])

    # Disabled accounts.
    op.add_column("users", sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True))

    # Deleted workspaces.
    op.add_column("workspaces", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "workspaces",
        sa.Column(
            "deleted_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_workspaces_deleted_by_users"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_constraint("fk_workspaces_deleted_by_users", "workspaces", type_="foreignkey")
    op.drop_column("workspaces", "deleted_by")
    op.drop_column("workspaces", "deleted_at")
    op.drop_column("users", "disabled_at")
    op.drop_index("ix_export_jobs_workspace_id", "export_jobs")
    op.drop_table("export_jobs")
    op.drop_column("import_jobs", "error_params")
    op.drop_column("import_jobs", "error_code")
    op.drop_index("ix_page_search_synced_ids", "page_search")
    op.execute("DROP INDEX ix_pages_title_trgm")
    op.drop_table("page_search")
    op.execute("DROP FUNCTION trameo_fold(text)")
    op.execute("DROP TEXT SEARCH CONFIGURATION trameo_fr")
