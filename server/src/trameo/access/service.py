"""Service public du module access : qui a quel rôle sur quel espace.

Résolution (docs/architecture.md, section 4.3) : on part de la ressource et on remonte
jusqu'à l'espace. En V1, seuls les espaces portent des entrées et seuls les utilisateurs
en reçoivent : la résolution se réduit à l'entrée directe de l'utilisateur sur l'espace.
"""

from dataclasses import dataclass
from typing import cast
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from trameo.access.models import AclEntry
from trameo.access.policy import Role

WORKSPACE = "workspace"
USER = "user"

# Verrou consultatif par espace : on ne retire jamais le dernier propriétaire.
_OWNER_LOCK = 0x7472_0005


class LastOwner(Exception):
    """L'espace doit garder au moins un propriétaire."""


@dataclass(frozen=True, slots=True)
class Membership:
    workspace_id: UUID
    user_id: UUID
    role: Role


class AccessService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def workspace_role(self, user_id: UUID, workspace_id: UUID) -> Role | None:
        async with self._engine.connect() as conn:
            role = (
                await conn.execute(
                    select(AclEntry.role).where(
                        AclEntry.resource_type == WORKSPACE,
                        AclEntry.resource_id == workspace_id,
                        AclEntry.principal_type == USER,
                        AclEntry.principal_id == user_id,
                    )
                )
            ).scalar_one_or_none()
            return cast(Role, role) if role is not None else None

    async def memberships_of(self, user_id: UUID) -> list[Membership]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AclEntry.resource_id, AclEntry.role)
                .where(
                    AclEntry.resource_type == WORKSPACE,
                    AclEntry.principal_type == USER,
                    AclEntry.principal_id == user_id,
                )
                .order_by(AclEntry.created_at)
            )
            return [Membership(row.resource_id, user_id, cast(Role, row.role)) for row in rows]

    async def members(self, workspace_id: UUID) -> list[Membership]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AclEntry.principal_id, AclEntry.role)
                .where(
                    AclEntry.resource_type == WORKSPACE,
                    AclEntry.resource_id == workspace_id,
                    AclEntry.principal_type == USER,
                )
                .order_by(AclEntry.created_at)
            )
            return [
                Membership(workspace_id, row.principal_id, cast(Role, row.role)) for row in rows
            ]

    async def workspaces_with_members(self) -> set[UUID]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AclEntry.resource_id).where(AclEntry.resource_type == WORKSPACE).distinct()
            )
            return set(rows.scalars())

    async def grant(self, workspace_id: UUID, user_id: UUID, role: Role) -> None:
        """Ajoute le membre, ou change son rôle. Refuse de retirer le dernier propriétaire."""
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT pg_advisory_xact_lock(:k, hashtext(:w))"),
                {"k": _OWNER_LOCK, "w": str(workspace_id)},
            )
            if role != "owner":
                await self._ensure_other_owner(conn, workspace_id, user_id)
            stmt = insert(AclEntry).values(
                resource_type=WORKSPACE,
                resource_id=workspace_id,
                principal_type=USER,
                principal_id=user_id,
                role=role,
            )
            await conn.execute(
                stmt.on_conflict_do_update(
                    constraint="uq_acl_entries_resource_principal", set_={"role": role}
                )
            )

    async def revoke(self, workspace_id: UUID, user_id: UUID) -> bool:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT pg_advisory_xact_lock(:k, hashtext(:w))"),
                {"k": _OWNER_LOCK, "w": str(workspace_id)},
            )
            await self._ensure_other_owner(conn, workspace_id, user_id)
            result = await conn.execute(
                delete(AclEntry).where(
                    AclEntry.resource_type == WORKSPACE,
                    AclEntry.resource_id == workspace_id,
                    AclEntry.principal_type == USER,
                    AclEntry.principal_id == user_id,
                )
            )
            return bool(result.rowcount)

    @staticmethod
    async def _ensure_other_owner(conn: AsyncConnection, workspace_id: UUID, user_id: UUID) -> None:
        rows = await conn.execute(
            select(AclEntry.principal_id).where(
                AclEntry.resource_type == WORKSPACE,
                AclEntry.resource_id == workspace_id,
                AclEntry.role == "owner",
            )
        )
        owners = set(rows.scalars())
        if owners == {user_id}:
            raise LastOwner("l'espace doit garder au moins un propriétaire")
