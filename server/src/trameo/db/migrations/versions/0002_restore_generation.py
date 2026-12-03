"""Restore generation of the instance (ADR 0019)

Revision: 0002_generation
Previous: 0001_initial
Created: 2026-12-03

`instance.generation` changes at each backup restore: devices holding local copies of an
earlier timeline start over from the server instead of pushing them back.

The id is not "0002": that one belonged to a squashed revision, taken over by
`trameo.db.migrate`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_generation"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "instance",
        sa.Column("generation", sa.Uuid(), nullable=False, server_default=sa.text("uuidv7()")),
    )


def downgrade() -> None:
    op.drop_column("instance", "generation")
