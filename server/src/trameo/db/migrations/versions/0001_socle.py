"""Socle : extensions PostgreSQL et table d'instance

Révision : 0001
Précédente :
Créée le : 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Recherche plein texte en français, sans accents, et recherche approchée.
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # Une seule ligne : identité de l'instance, utile aux sauvegardes et au support.
    op.create_table(
        "instance",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("singleton", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint("singleton", name="singleton"),
        sa.UniqueConstraint("singleton", name="uq_instance_singleton"),
    )
    op.execute("INSERT INTO instance DEFAULT VALUES")


def downgrade() -> None:
    op.drop_table("instance")
