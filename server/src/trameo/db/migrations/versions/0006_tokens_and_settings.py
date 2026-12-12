"""Personal tokens, instance settings, image icons, synced orphans (v0.1.2)

Revision: 0006_tokens_and_settings
Previous: 0005_history_and_activity
Created: 2026-12-11

Squashes 0006_personal_tokens to 0009_synced_orphans, before release 0.1.2.

- `api_tokens` (#212; ADR 0037): one row per personal access token. Only the SHA-256 digest
  of the token is kept, with its last four characters to tell tokens apart in a list.
  `access` is `read` or `write`; `workspace_ids` limits the token to some workspaces (null:
  all of them).
- `instance_settings` (#2; ADR 0038): a single row of settings the administrator changes
  from the interface, as JSON. The first one is `pdf_export` (`browser` or `server`).
- `pages.icon` (#22; ADR 0015) widened from 32 to 64 characters: an uploaded image is stored
  as `file:<uuid>` (41 characters).
- `synced_orphans` (#35; ADR 0028): the synced contents of a workspace that no page shows
  any more (trash included, directly or through another synced content), since when. Kept
  up to date by the search indexer; a content orphaned for longer than the grace period is
  removed.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, UUID

revision: str = "0006_tokens_and_settings"
down_revision: str | None = "0005_history_and_activity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(32), nullable=False, unique=True),
        sa.Column("last_chars", sa.String(4), nullable=False),
        sa.Column("access", sa.String(8), nullable=False),
        sa.Column("workspace_ids", ARRAY(sa.Uuid()), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_ip", INET(), nullable=True),
        sa.CheckConstraint("access IN ('read', 'write')", name="access_known"),
    )
    op.create_index("ix_api_tokens_user_id", "api_tokens", ["user_id"])

    op.create_table(
        "instance_settings",
        sa.Column("singleton", sa.Boolean(), primary_key=True, server_default=sa.text("true")),
        sa.Column("value", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.CheckConstraint("singleton", name="singleton"),
    )

    op.alter_column("pages", "icon", type_=sa.String(64), existing_type=sa.String(32))

    op.create_table(
        "synced_orphans",
        sa.Column("content_id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "orphaned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_synced_orphans_workspace_id", "synced_orphans", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_synced_orphans_workspace_id", "synced_orphans")
    op.drop_table("synced_orphans")
    op.execute("UPDATE pages SET icon = NULL WHERE length(icon) > 32")
    op.alter_column("pages", "icon", type_=sa.String(32), existing_type=sa.String(64))
    op.drop_table("instance_settings")
    op.drop_table("api_tokens")
