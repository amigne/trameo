"""Deleted workspaces (#42)

Revision: 0008_deleted_workspaces
Previous: 0007_disabled_accounts
Created: 2026-12-05

- `workspaces.deleted_at`: set when an owner deletes the workspace. Its members lose access
  at once; an administrator may restore it until it is erased for good, after a delay.
- `workspaces.deleted_by`: the account that deleted it, if it still exists.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_deleted_workspaces"
down_revision: str | None = "0007_disabled_accounts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workspaces", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "workspaces",
        sa.Column(
            "deleted_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_workspaces_deleted_by_users"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_constraint("fk_workspaces_deleted_by_users", "workspaces", type_="foreignkey")
    op.drop_column("workspaces", "deleted_by")
    op.drop_column("workspaces", "deleted_at")
