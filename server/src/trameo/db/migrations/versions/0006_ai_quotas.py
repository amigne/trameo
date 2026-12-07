"""Token quotas on AI keys (ADR 0032, #81)

Revision: 0006_ai_quotas
Previous: 0005_ai
Created: 2026-12-06

A global or workspace key may limit the tokens each person uses with it per day, week or
month: `quota_tokens` and `quota_period` on `ai_keys`, both empty for no limit.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_ai_quotas"
down_revision: str | None = "0005_ai"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ai_keys", sa.Column("quota_tokens", sa.BigInteger(), nullable=True))
    op.add_column("ai_keys", sa.Column("quota_period", sa.String(length=8), nullable=True))
    op.create_index(
        "ix_ai_usage_user_key_created_at", "ai_usage", ["user_id", "key_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_ai_usage_user_key_created_at", table_name="ai_usage")
    op.drop_column("ai_keys", "quota_period")
    op.drop_column("ai_keys", "quota_tokens")
