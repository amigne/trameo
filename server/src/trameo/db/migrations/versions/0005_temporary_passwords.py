"""Temporary passwords to change at the next sign-in (#127)

Revision: 0005_temporary_passwords
Previous: 0004_comments_and_ai
Created: 2026-12-08

`users.temporary_password_until`: set when an administrator issues a temporary password.
While it is set, the account must choose a new password right after signing in; past
that date, the temporary password no longer signs in.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_temporary_passwords"
down_revision: str | None = "0004_comments_and_ai"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("temporary_password_until", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "temporary_password_until")
