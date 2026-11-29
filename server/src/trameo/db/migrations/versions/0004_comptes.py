"""Comptes, sessions, invitations, droits (ACL) et espaces personnels

Révision : 0004
Précédente : 0003
Créée le : 2026-11-29

Les espaces existants n'ont encore aucun membre : le premier compte administrateur, créé
à la configuration de l'instance, en devient propriétaire (`trameo.api.v1.auth`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _created_at() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    # --- identity ---------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        # Toujours enregistrée en minuscules (comparaison sans casse).
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
        _created_at(),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint("email = lower(email)", name="email_lowercase"),
    )
    op.create_table(
        "sessions",
        # Empreinte SHA-256 du jeton du cookie : le jeton lui-même n'est jamais stocké.
        sa.Column("token_hash", sa.LargeBinary(32), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        _created_at(),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_agent", sa.String(300), nullable=True),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("token_hash", sa.LargeBinary(32), nullable=False),
        # Adresse imposée, ou libre si NULL.
        sa.Column("email", sa.String(320), nullable=True),
        # Espace à rejoindre à l'inscription, et rôle dans cet espace (sans clé étrangère :
        # les modules ne partagent pas leurs tables).
        sa.Column("workspace_id", sa.Uuid(), nullable=True),
        sa.Column("role", sa.String(16), nullable=True),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        _created_at(),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "accepted_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("token_hash", name="uq_invitations_token_hash"),
    )
    # Code à usage unique demandé pour créer le premier compte (affiché dans le journal).
    op.create_table(
        "setup_codes",
        sa.Column("singleton", sa.Boolean(), primary_key=True, server_default=sa.true()),
        sa.Column("code_hash", sa.LargeBinary(32), nullable=False),
        _created_at(),
        sa.CheckConstraint("singleton", name="singleton"),
    )

    # --- access -----------------------------------------------------------------
    op.create_table(
        "acl_entries",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("resource_type", sa.String(16), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("principal_type", sa.String(16), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("inherit", sa.Boolean(), nullable=False, server_default=sa.true()),
        _created_at(),
        sa.UniqueConstraint(
            "resource_type",
            "resource_id",
            "principal_type",
            "principal_id",
            name="uq_acl_entries_resource_principal",
        ),
        sa.CheckConstraint("role IN ('owner', 'editor', 'commenter', 'viewer')", name="role_known"),
    )
    op.create_index("ix_acl_entries_principal", "acl_entries", ["principal_type", "principal_id"])

    # --- workspaces -------------------------------------------------------------
    op.add_column("workspaces", sa.Column("personal_owner_id", sa.Uuid(), nullable=True))
    op.create_unique_constraint(
        "uq_workspaces_personal_owner_id", "workspaces", ["personal_owner_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_workspaces_personal_owner_id", "workspaces")
    op.drop_column("workspaces", "personal_owner_id")
    op.drop_table("acl_entries")
    op.drop_table("setup_codes")
    op.drop_table("invitations")
    op.drop_table("sessions")
    op.drop_table("users")
