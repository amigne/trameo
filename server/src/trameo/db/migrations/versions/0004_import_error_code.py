"""Import errors with a code (ADR 0027)

Revision: 0004_import_error_code
Previous: 0003_search
Created: 2026-12-04

- `import_jobs.error_code` and `import_jobs.error_params`: the stable code of a failed
  import and the values its message names, translated by the client; `error` keeps the
  English message.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_import_error_code"
down_revision: str | None = "0003_search"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("import_jobs", sa.Column("error_code", sa.String(64), nullable=True))
    op.add_column(
        "import_jobs",
        sa.Column("error_params", postgresql.JSONB(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("import_jobs", "error_params")
    op.drop_column("import_jobs", "error_code")
