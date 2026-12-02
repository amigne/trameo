"""Initial schema: instance, sync, workspaces and pages, accounts and access, tags, files,
imports

Revision: 0001_initial
Previous:
Created: 2026-12-02

Replaces the revisions written before the first release (squashed twice: 0001 to 0008,
then that 0001 and 0002): same tables, columns, constraints, indexes, functions and
triggers. Databases at an old head are taken over by `trameo.db.migrate`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _created_at() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    # French full-text search without accents, and fuzzy search.
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # --- instance ---------------------------------------------------------------------
    # One row: identity of the instance, for backups and support.
    op.create_table(
        "instance",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("singleton", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint("singleton", name="singleton"),
        sa.UniqueConstraint("singleton", name="uq_instance_singleton"),
    )
    op.execute("INSERT INTO instance DEFAULT VALUES")

    # --- sync: append-only Yjs updates and snapshots ----------------------------------
    op.create_table(
        "doc_updates",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("doc_id", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        _created_at(),
    )
    op.create_index("ix_doc_updates_doc_id_id", "doc_updates", ["doc_id", "id"])
    op.create_table(
        "doc_snapshots",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("doc_id", sa.String(64), nullable=False),
        sa.Column("upto_update_id", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.LargeBinary(), nullable=False),
        _created_at(),
    )
    op.create_index("ix_doc_snapshots_doc_id_upto", "doc_snapshots", ["doc_id", "upto_update_id"])
    # Append only: a stored update never changes (history, time travel).
    op.execute(
        """
        CREATE FUNCTION doc_updates_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'doc_updates est en ajout seul';
        END $$;
        CREATE TRIGGER doc_updates_append_only BEFORE UPDATE ON doc_updates
          FOR EACH ROW EXECUTE FUNCTION doc_updates_append_only();
        """
    )

    # --- identity ---------------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        # Always stored in lower case (case-insensitive comparison).
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
        _created_at(),
        sa.Column(
            "preferences",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint("email = lower(email)", name="email_lowercase"),
    )
    op.create_table(
        "sessions",
        # SHA-256 of the cookie token: the token itself is never stored.
        sa.Column("token_hash", sa.LargeBinary(32), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        _created_at(),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_agent", sa.String(300), nullable=True),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("token_hash", sa.LargeBinary(32), nullable=False),
        # Required address, or any when NULL.
        sa.Column("email", sa.String(320), nullable=True),
        # Workspace joined on sign-up and role there (no foreign key: modules do not share
        # their tables).
        sa.Column("workspace_id", sa.Uuid(), nullable=True),
        sa.Column("role", sa.String(16), nullable=True),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        _created_at(),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "accepted_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("token_hash", name="uq_invitations_token_hash"),
    )
    # One-time code asked to create the first account (shown in the log).
    op.create_table(
        "setup_codes",
        sa.Column("singleton", sa.Boolean(), primary_key=True, server_default=sa.true()),
        sa.Column("code_hash", sa.LargeBinary(32), nullable=False),
        _created_at(),
        sa.CheckConstraint("singleton", name="singleton"),
    )

    # --- access -----------------------------------------------------------------------
    op.create_table(
        "acl_entries",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("resource_type", sa.String(16), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("principal_type", sa.String(16), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("inherit", sa.Boolean(), nullable=False, server_default=sa.true()),
        _created_at(),
        sa.UniqueConstraint(
            "resource_type",
            "resource_id",
            "principal_type",
            "principal_id",
            name="uq_acl_entries_resource_principal",
        ),
        sa.CheckConstraint("role IN ('owner', 'editor', 'commenter', 'viewer')", name="role_known"),
    )
    op.create_index("ix_acl_entries_principal", "acl_entries", ["principal_type", "principal_id"])

    # --- workspaces and projections of their root document (not authoritative) --------
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("name", sa.String(200), nullable=False),
        _created_at(),
        sa.Column("personal_owner_id", sa.Uuid(), nullable=True),
        sa.UniqueConstraint("personal_owner_id", name="uq_workspaces_personal_owner_id"),
    )
    op.create_table(
        "pages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("position", sa.String(128), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("icon", sa.String(32), nullable=True),
        sa.Column("trashed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "projected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("kind", sa.String(32), nullable=False, server_default=sa.text("'page'")),
    )
    op.create_index("ix_pages_workspace_id_parent_id", "pages", ["workspace_id", "parent_id"])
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
            "page_id", sa.Uuid(), sa.ForeignKey("pages.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "tag_id", sa.Uuid(), sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True
        ),
    )
    op.create_index("ix_page_tags_tag_id", "page_tags", ["tag_id"])

    # Workspace that first held each page id, for good: a purged page's stored content
    # cannot be claimed by adding its id to another tree.
    op.create_table(
        "page_owners",
        sa.Column("page_id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid()),
    )
    op.create_index("ix_page_owners_workspace_id", "page_owners", ["workspace_id"])

    # --- files ------------------------------------------------------------------------
    op.create_table(
        "blobs",
        sa.Column("sha256", sa.String(64), primary_key=True),
        sa.Column("size", sa.BigInteger(), nullable=False),
        _created_at(),
        sa.Column(
            "used_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "attachments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sha256", sa.String(64), sa.ForeignKey("blobs.sha256"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("media_type", sa.String(255), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        _created_at(),
        sa.Column("released_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_attachments_workspace_id", "attachments", ["workspace_id"])
    op.create_index("ix_attachments_sha256", "attachments", ["sha256"])
    # Projection of the page documents: not authoritative. A citation of a file gives
    # read access only once granted.
    op.create_table(
        "attachment_refs",
        sa.Column("attachment_id", sa.Uuid(), primary_key=True),
        sa.Column("page_id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid()),
        sa.Column("granted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_attachment_refs_page_id", "attachment_refs", ["page_id"])

    # --- imports (ADR 0010) -----------------------------------------------------------
    op.create_table(
        "import_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("archive_name", sa.Text(), nullable=False),
        sa.Column("parent_id", sa.Uuid()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("phase", sa.String(32), nullable=False, server_default=""),
        sa.Column("done", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("folder_id", sa.Uuid()),
        sa.Column(
            "report",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("error", sa.Text()),
        _created_at(),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_import_jobs_workspace_id", "import_jobs", ["workspace_id"])


def downgrade() -> None:
    for table in (
        "import_jobs",
        "attachment_refs",
        "attachments",
        "blobs",
        "page_tags",
        "tags",
        "page_owners",
        "pages",
        "workspaces",
        "acl_entries",
        "setup_codes",
        "invitations",
        "sessions",
        "users",
    ):
        op.drop_table(table)
    op.execute("DROP TRIGGER doc_updates_append_only ON doc_updates")
    op.execute("DROP FUNCTION doc_updates_append_only()")
    op.drop_table("doc_snapshots")
    op.drop_table("doc_updates")
    op.drop_table("instance")
