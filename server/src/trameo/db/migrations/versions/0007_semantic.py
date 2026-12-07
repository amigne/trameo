"""Semantic search (ADR 0033, #121)

Revision: 0007_semantic
Previous: 0006_ai_quotas
Created: 2026-12-07

- the `vector` extension (pgvector);
- `page_embeddings`: the chunks of each page, their embedding (any dimension: the model is
  chosen by the administrator) and their full-text vector for the hybrid ranking;
- `page_embedding_sources`: per page, the model and the hash of the text it was embedded
  from, so that an unchanged page is never sent twice.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_semantic"
down_revision: str | None = "0006_ai_quotas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    available = bind.scalar(
        sa.text("SELECT count(*) FROM pg_available_extensions WHERE name = 'vector'")
    )
    if not available:
        raise RuntimeError(
            "The PostgreSQL extension 'vector' (pgvector) is missing: use the image "
            "pgvector/pgvector:0.8.7-pg19-trixie (see docker-compose.yml), then migrate again."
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
