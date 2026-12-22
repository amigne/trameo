"""Home page of a workspace (v0.4.0)

Revision: 0014_workspace_home
Previous: 0013_ai_cost
Created: 2026-12-21

- `workspaces.home_page_id` (#99): the page Home opens, chosen by an owner; null: the
  first page of the tree, as before.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_workspace_home"
down_revision: str | None = "0013_ai_cost"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workspaces", sa.Column("home_page_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("workspaces", "home_page_id")
