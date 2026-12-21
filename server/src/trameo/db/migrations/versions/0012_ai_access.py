"""AI access per folder or page (v0.4.0)

Revision: 0012_ai_access
Previous: 0011_mcp_oauth
Created: 2026-12-21

- `pages.ai_access` (#112): who may read the page with AI, inherited from its ancestors
  ("all", "local" for local models only, "off"). Projected from the root document; no
  page has a setting yet, so every page starts at "all".
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_ai_access"
down_revision: str | None = "0011_mcp_oauth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "pages",
        sa.Column(
            "ai_access", sa.String(length=8), nullable=False, server_default=sa.text("'all'")
        ),
    )


def downgrade() -> None:
    op.drop_column("pages", "ai_access")
