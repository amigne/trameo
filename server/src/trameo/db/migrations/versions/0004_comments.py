"""Comments and notifications (ADR 0031, #57)

Revision: 0004_comments
Previous: 0003_search_and_admin
Created: 2026-12-06

- `comment_index`: one row per comment of the comments documents, kept up to date by the
  API; compared with a document, it tells which comments and mentions are new;
- `notifications`: what an account is told about (mentioned in a comment, reply in a
  thread it is in), unique per account and comment, and when it was read.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_comments"
down_revision: str | None = "0003_search_and_admin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "comment_index",
        sa.Column("comment_id", sa.String(64), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.String(64), nullable=False),
        sa.Column("author_id", sa.String(64), nullable=False),
        sa.Column("mentions", postgresql.ARRAY(sa.String(64)), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("comment_id", name=op.f("pk_comment_index")),
    )
    op.create_index(op.f("ix_comment_index_page_id"), "comment_index", ["page_id"])
    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.String(64), nullable=False),
        sa.Column("comment_id", sa.String(64), nullable=False),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notifications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
        sa.UniqueConstraint("user_id", "comment_id", name=op.f("uq_notifications_user_id")),
    )
    op.create_index(op.f("ix_notifications_comment_id"), "notifications", ["comment_id"])
    op.create_index(
        "ix_notifications_user_id_created_at", "notifications", ["user_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("comment_index")
