"""AI usage counted in money (v0.4.0)

Revision: 0013_ai_cost
Previous: 0012_ai_access
Created: 2026-12-21

- `ai_usage.cost` (#76): what a request cost, in the instance's currency when it was made;
  null when the model has no price (past requests too).
- `ai_keys.quota_amount`: a quota per person in money, next to the quota in tokens.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_ai_cost"
down_revision: str | None = "0012_ai_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ai_usage", sa.Column("cost", sa.Numeric(18, 6), nullable=True))
    op.add_column("ai_keys", sa.Column("quota_amount", sa.Numeric(18, 6), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_keys", "quota_amount")
    op.drop_column("ai_usage", "cost")
