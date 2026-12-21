"""OAuth for MCP connectors (v0.4.0)

Revision: 0011_mcp_oauth
Previous: 0010_ai_guidelines
Created: 2026-12-21

- `oauth_clients` (#498): applications registered through OAuth dynamic client
  registration, public clients with their redirect addresses.
- `oauth_codes`: authorization codes, single use, bound to PKCE.
- `api_tokens.oauth_client_id`, `refresh_hash`, `previous_refresh_hash`,
  `refresh_expires_at`: a token given to an application is short-lived and renewed with a
  rotating refresh token.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_mcp_oauth"
down_revision: str | None = "0010_ai_guidelines"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oauth_clients",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("redirect_uris", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_ip", postgresql.INET(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oauth_clients")),
    )
    op.create_table(
        "oauth_codes",
        sa.Column("code_hash", sa.LargeBinary(length=32), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("redirect_uri", sa.Text(), nullable=False),
        sa.Column("code_challenge", sa.String(length=128), nullable=False),
        sa.Column("access", sa.String(length=8), nullable=False),
        sa.Column("workspace_ids", postgresql.ARRAY(sa.Uuid()), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("access IN ('read', 'write')", name=op.f("ck_oauth_codes_access_known")),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["oauth_clients.id"],
            name=op.f("fk_oauth_codes_client_id_oauth_clients"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_oauth_codes_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("code_hash", name=op.f("pk_oauth_codes")),
    )
    op.create_index(op.f("ix_oauth_codes_client_id"), "oauth_codes", ["client_id"])
    op.add_column("api_tokens", sa.Column("oauth_client_id", sa.Uuid(), nullable=True))
    op.add_column("api_tokens", sa.Column("refresh_hash", sa.LargeBinary(length=32), nullable=True))
    op.add_column(
        "api_tokens", sa.Column("previous_refresh_hash", sa.LargeBinary(length=32), nullable=True)
    )
    op.add_column(
        "api_tokens", sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_api_tokens_oauth_client_id_oauth_clients"),
        "api_tokens",
        "oauth_clients",
        ["oauth_client_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(op.f("ix_api_tokens_oauth_client_id"), "api_tokens", ["oauth_client_id"])
    op.create_unique_constraint(op.f("uq_api_tokens_refresh_hash"), "api_tokens", ["refresh_hash"])
    op.create_index(
        op.f("ix_api_tokens_previous_refresh_hash"), "api_tokens", ["previous_refresh_hash"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_api_tokens_previous_refresh_hash"), table_name="api_tokens")
    op.drop_constraint(op.f("uq_api_tokens_refresh_hash"), "api_tokens", type_="unique")
    op.drop_index(op.f("ix_api_tokens_oauth_client_id"), table_name="api_tokens")
    op.drop_constraint(
        op.f("fk_api_tokens_oauth_client_id_oauth_clients"), "api_tokens", type_="foreignkey"
    )
    op.drop_column("api_tokens", "refresh_expires_at")
    op.drop_column("api_tokens", "previous_refresh_hash")
    op.drop_column("api_tokens", "refresh_hash")
    op.drop_column("api_tokens", "oauth_client_id")
    op.drop_index(op.f("ix_oauth_codes_client_id"), table_name="oauth_codes")
    op.drop_table("oauth_codes")
    op.drop_table("oauth_clients")
