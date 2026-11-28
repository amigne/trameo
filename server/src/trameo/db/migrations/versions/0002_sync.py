"""Synchro : mises à jour Yjs en ajout seul et instantanés

Révision : 0002
Précédente : 0001
Créée le : 2026-11-28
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
        "doc_updates",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("doc_id", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_doc_updates_doc_id_id", "doc_updates", ["doc_id", "id"])

    op.create_table(
        "doc_snapshots",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("doc_id", sa.String(64), nullable=False),
        sa.Column("upto_update_id", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_doc_snapshots_doc_id_upto", "doc_snapshots", ["doc_id", "upto_update_id"])

    # Ajout seul : une mise à jour enregistrée ne se modifie jamais (historique, voyage dans le temps).
    op.execute(
        """
        CREATE FUNCTION doc_updates_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'doc_updates est en ajout seul';
        END $$;
        CREATE TRIGGER doc_updates_append_only BEFORE UPDATE ON doc_updates
          FOR EACH ROW EXECUTE FUNCTION doc_updates_append_only();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER doc_updates_append_only ON doc_updates")
    op.execute("DROP FUNCTION doc_updates_append_only()")
    op.drop_table("doc_snapshots")
    op.drop_table("doc_updates")
