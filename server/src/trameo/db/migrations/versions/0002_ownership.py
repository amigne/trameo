"""Page ids owned for good by their workspace; granted file citations

Revision: 0002
Previous: 0001
Created: 2026-12-02

- `page_owners`: the workspace that first held each page id. Filled from the current
  projection; content without a known workspace is reserved for nobody at startup.
- `attachment_refs.granted`: a citation of a file gives read access only once granted.
  Existing citations start ungranted and are checked again at the next change of their
  page.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "page_owners",
        sa.Column("page_id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid()),
    )
    op.create_index("ix_page_owners_workspace_id", "page_owners", ["workspace_id"])
    op.execute("INSERT INTO page_owners (page_id, workspace_id) SELECT id, workspace_id FROM pages")
    op.add_column(
        "attachment_refs",
        sa.Column("granted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("attachment_refs", "granted")
    op.drop_table("page_owners")
