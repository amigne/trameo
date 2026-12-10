"""Image icons (#22; ADR 0015)

Revision: 0008_image_icons
Previous: 0007_instance_settings
Created: 2026-12-10

- `pages.icon` widened from 32 to 64 characters: an uploaded image is stored as
  `file:<uuid>` (41 characters).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_image_icons"
down_revision: str | None = "0007_instance_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("pages", "icon", type_=sa.String(64), existing_type=sa.String(32))


def downgrade() -> None:
    op.execute("UPDATE pages SET icon = NULL WHERE length(icon) > 32")
    op.alter_column("pages", "icon", type_=sa.String(32), existing_type=sa.String(64))
