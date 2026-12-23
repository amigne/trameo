"""Local-only AI conversations (v0.4.1)

Revision: 0017_conversation_local_only
Previous: 0016_cleanup_dismissals
Created: 2026-12-22

- `ai_conversations.local_only` (#683): a conversation started with a local model only, so
  it cannot be continued with an online key.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017_conversation_local_only"
down_revision: str | None = "0016_cleanup_dismissals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE ai_conversations ADD COLUMN local_only boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE ai_conversations DROP COLUMN local_only")
