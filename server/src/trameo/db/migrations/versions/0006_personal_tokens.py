"""Personal access tokens (#212; ADR 0037)

Revision: 0006_personal_tokens
Previous: 0005_history_and_activity
Created: 2026-12-10

- `api_tokens`: one row per personal access token. Only the SHA-256 digest of the token is
  kept, with its last four characters to tell tokens apart in a list. `access` is `read`
  or `write`; `workspace_ids` limits the token to some workspaces (null: all of them).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, INET

revision: str = "0006_personal_tokens"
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


def downgrade() -> None:
    op.drop_table("api_tokens")
