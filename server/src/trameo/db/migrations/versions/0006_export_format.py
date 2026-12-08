"""Format of a workspace export (#11)

Revision: 0006_export_format
Previous: 0005_temporary_passwords
Created: 2026-12-08

`export_jobs.format`: `markdown` (ADR 0029) or `trameo`, the archive that moves a whole
workspace to another Trameo instance (ADR 0034).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_export_format"
down_revision: str | None = "0005_temporary_passwords"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "export_jobs",
        sa.Column("format", sa.String(16), nullable=False, server_default="markdown"),
    )


def downgrade() -> None:
    op.drop_column("export_jobs", "format")
