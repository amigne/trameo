"""Comments, AI and semantic search (ADR 0031, 0032, 0033; #57, #77, #81, #121)

Revision: 0004_comments_and_ai
Previous: 0003_search_and_admin
Created: 2026-12-07

Squashes the revisions 0004_comments to 0007_semantic, written before they reached a
production server; `trameo.db.migrate` takes over a database at 0007_semantic.

- `comment_index`: one row per comment of the comments documents, kept up to date by the
  API; compared with a document, it tells which comments and mentions are new;
- `notifications`: what an account is told about (mentioned in a comment, reply in a
  thread it is in, the administrator changed the order of the levels of AI keys), unique
  per account and comment, and when it was read; a notification may concern no page;
- `ai_settings`: the instance settings of AI, one JSON row;
- `ai_workspace_settings`: AI turned off in a workspace by its owner;
- `ai_keys`: API keys at three levels (global, workspace, personal), encrypted with the
  master key of the environment; a global or workspace key may limit the tokens each
  person uses with it per day, week or month (`quota_tokens`, `quota_period`, both empty
  for no limit);
- `ai_conversations`, `ai_messages`: chat history, readable by its author only;
- `ai_usage`: one row per request, in tokens;
- the `vector` extension (pgvector);
- `page_embeddings`: the chunks of each page, their embedding (any dimension: the model is
  chosen by the administrator) and their full-text vector for the hybrid ranking;
- `page_embedding_sources`: per page, the model and the hash of the text it was embedded
  from, so that an unchanged page is never sent twice.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_comments_and_ai"
down_revision: str | None = "0003_search_and_admin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _now() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    # Checked first: without pgvector, nothing is created.
    bind = op.get_bind()
    available = bind.scalar(
        sa.text("SELECT count(*) FROM pg_available_extensions WHERE name = 'vector'")
    )
    if not available:
        raise RuntimeError(
            "The PostgreSQL extension 'vector' (pgvector) is missing: use the image "
            "pgvector/pgvector:0.8.7-pg19-trixie (see docker-compose.yml), then migrate again."
        )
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
        sa.Column("page_id", sa.Uuid(), nullable=True),
        sa.Column("thread_id", sa.String(64), nullable=True),
        sa.Column("comment_id", sa.String(64), nullable=True),
        sa.Column("actor_id", sa.String(64), nullable=True),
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
    op.create_table(
        "ai_settings",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("value", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_settings")),
    )
    op.create_table(
        "ai_workspace_settings",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("disabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_ai_workspace_settings_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_ai_workspace_settings_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("workspace_id", name=op.f("pk_ai_workspace_settings")),
    )
    op.create_table(
        "ai_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=True),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("base_url", sa.String(500), nullable=True),
        sa.Column("secret", sa.LargeBinary(), nullable=True),
        sa.Column("master_id", sa.String(16), nullable=True),
        sa.Column("hint", sa.String(8), server_default="", nullable=False),
        sa.Column("roles", postgresql.ARRAY(sa.String(16)), server_default="{}", nullable=False),
        sa.Column("models", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("default_model", sa.String(200), nullable=True),
        _now(),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("quota_tokens", sa.BigInteger(), nullable=True),
        sa.Column("quota_period", sa.String(length=8), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_ai_keys_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_ai_keys_owner_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_keys")),
    )
    op.create_index("ix_ai_keys_level_workspace_id", "ai_keys", ["level", "workspace_id"])
    op.create_index("ix_ai_keys_owner_id", "ai_keys", ["owner_id"])
    op.create_table(
        "ai_conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        _now(),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_ai_conversations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_ai_conversations_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_conversations")),
    )
    op.create_index(
        "ix_ai_conversations_user_workspace",
        "ai_conversations",
        ["user_id", "workspace_id", "updated_at"],
    )
    op.create_table(
        "ai_messages",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("pages", postgresql.ARRAY(sa.Uuid()), server_default="{}", nullable=False),
        sa.Column("model", sa.String(200), nullable=True),
        sa.Column("error", sa.String(32), nullable=True),
        _now(),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["ai_conversations.id"],
            name=op.f("fk_ai_messages_conversation_id_ai_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_messages")),
    )
    op.create_index(op.f("ix_ai_messages_conversation_id"), "ai_messages", ["conversation_id"])
    op.create_index(op.f("ix_ai_messages_created_at"), "ai_messages", ["created_at"])
    op.create_table(
        "ai_usage",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=True),
        sa.Column("key_id", sa.Uuid(), nullable=True),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("feature", sa.String(16), nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("images", sa.Integer(), server_default="0", nullable=False),
        sa.Column("estimated", sa.Boolean(), server_default="false", nullable=False),
        _now(),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_ai_usage_user_id_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_ai_usage_workspace_id_workspaces"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["key_id"], ["ai_keys.id"], name=op.f("fk_ai_usage_key_id_ai_keys"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_usage")),
    )
    op.create_index("ix_ai_usage_key_id_created_at", "ai_usage", ["key_id", "created_at"])
    op.create_index("ix_ai_usage_user_id_created_at", "ai_usage", ["user_id", "created_at"])
    op.create_index(
        "ix_ai_usage_user_key_created_at", "ai_usage", ["user_id", "key_id", "created_at"]
    )
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    # The vector has no fixed dimension: it is the one of the model chosen.
    op.execute(
        """
        CREATE TABLE page_embeddings (
          page_id uuid NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
          chunk smallint NOT NULL,
          model varchar(300) NOT NULL,
          content text NOT NULL,
          embedding vector NOT NULL,
          tsv tsvector GENERATED ALWAYS AS (to_tsvector('trameo_fr'::regconfig, content)) STORED,
          PRIMARY KEY (page_id, chunk)
        )
        """
    )
    op.create_index("ix_page_embeddings_model", "page_embeddings", ["model"])
    op.create_index("ix_page_embeddings_tsv", "page_embeddings", ["tsv"], postgresql_using="gin")
    op.create_table(
        "page_embedding_sources",
        sa.Column(
            "page_id",
            sa.Uuid(),
            sa.ForeignKey("pages.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("model", sa.String(length=300), nullable=False),
        sa.Column("source_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "embedded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def downgrade() -> None:
    op.drop_table("page_embedding_sources")
    op.drop_table("page_embeddings")
    op.execute("DROP EXTENSION IF EXISTS vector")
    op.drop_table("ai_usage")
    op.drop_table("ai_messages")
    op.drop_table("ai_conversations")
    op.drop_table("ai_keys")
    op.drop_table("ai_workspace_settings")
    op.drop_table("ai_settings")
    op.drop_table("notifications")
    op.drop_table("comment_index")
