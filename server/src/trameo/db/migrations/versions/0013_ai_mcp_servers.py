"""MCP servers of the assistant (#217)

Revision: 0013_ai_mcp_servers
Previous: 0012_page_reviews
Created: 2026-12-13

- `ai_mcp_servers`: MCP servers declared by the administrator, with a sealed header.
- `ai_workspace_settings.mcp_servers`: those a workspace lets the assistant use.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_ai_mcp_servers"
down_revision: str | None = "0012_page_reviews"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_mcp_servers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("header", sa.String(100), server_default="Authorization", nullable=False),
        sa.Column("secret", sa.LargeBinary(), nullable=True),
        sa.Column("master_id", sa.String(16), nullable=True),
        sa.Column("hint", sa.String(8), server_default="", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_mcp_servers")),
    )
    op.add_column(
        "ai_workspace_settings",
        sa.Column(
            "mcp_servers",
            postgresql.ARRAY(sa.Uuid()),
            server_default="{}",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("ai_workspace_settings", "mcp_servers")
    op.drop_table("ai_mcp_servers")
