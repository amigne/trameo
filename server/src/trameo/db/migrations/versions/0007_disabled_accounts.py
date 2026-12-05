"""Disabled accounts (#39)

Revision: 0007_disabled_accounts
Previous: 0006_export_jobs
Created: 2026-12-05

- `users.disabled_at`: set while an administrator has disabled the account; it can then
  neither sign in nor use an open session.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_disabled_accounts"
down_revision: str | None = "0006_export_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "disabled_at")
