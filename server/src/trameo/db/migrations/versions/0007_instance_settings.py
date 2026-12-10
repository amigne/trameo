"""Settings of the instance (#2; ADR 0038)

Revision: 0007_instance_settings
Previous: 0006_personal_tokens
Created: 2026-12-10

- `instance_settings`: a single row of settings the administrator changes from the
  interface, as JSON. The first one is `pdf_export` (`browser` or `server`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0007_instance_settings"
down_revision: str | None = "0006_personal_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_table("instance_settings")
