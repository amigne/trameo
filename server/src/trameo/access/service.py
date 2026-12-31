"""Public service of the access module: who has which role on which workspace.

Resolution (docs/architecture.md, section 4.3): start from the resource and go up to the
workspace. In V1, only workspaces carry entries and only users receive them: resolution
comes down to the user's direct entry on the workspace.
"""

from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.orm import aliased

from trameo.access.models import AclEntry
from trameo.access.policy import Role
from trameo.access.scope import CURRENT, ScopeArg, cap_role
from trameo.core.errors import UserError

WORKSPACE = "workspace"
# Entries of a deleted workspace (#42): they grant nothing, and come back with it.
DELETED_WORKSPACE = "deleted_space"
USER = "user"

# Advisory lock per workspace: the last owner is never removed.
_OWNER_LOCK = 0x7472_0005


class LastOwner(UserError):
    """The workspace must keep at least one owner."""

    code = "last_owner"


@dataclass(frozen=True, slots=True)
class Membership:
    workspace_id: UUID
    user_id: UUID
    role: Role


async def _all(_conn: AsyncConnection, user_ids: Collection[UUID]) -> set[UUID]:
    return set(user_ids)


class AccessService:
    """`active`: the accounts, among those given, that are not disabled."""

    def __init__(
        self,
        engine: AsyncEngine,
        active: Callable[[AsyncConnection, Collection[UUID]], Awaitable[set[UUID]]] = _all,
    ) -> None:
        self._engine = engine
        self._active = active

    async def workspace_role(self, user_id: UUID, workspace_id: UUID) -> Role | None:
        """The role `user_id` may use in this request: the stored one, capped by the
        personal access token the request runs with, if any (ADR 0037)."""
        return cap_role(user_id, workspace_id, await self.stored_role(user_id, workspace_id))

    async def stored_role(self, user_id: UUID, workspace_id: UUID) -> Role | None:
        """The role granted to `user_id`, whatever the request: for caches shared by every
        request, which cap it themselves (`cap_role`)."""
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

    async def memberships_of(self, user_id: UUID, scope: ScopeArg = CURRENT) -> list[Membership]:
        """The workspaces of `user_id` with their roles, capped by `scope` (`cap_role`)."""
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
            found = [
                (row.resource_id, cap_role(user_id, row.resource_id, row.role, scope))
                for row in rows
            ]
            return [Membership(ws, user_id, role) for ws, role in found if role is not None]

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

    async def owners_of(self, workspace_ids: list[UUID]) -> dict[UUID, set[UUID]]:
        """The owners of each of these workspaces, in one query (#570)."""
        if not workspace_ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AclEntry.resource_id, AclEntry.principal_id).where(
                    AclEntry.resource_type == WORKSPACE,
                    AclEntry.resource_id.in_(workspace_ids),
                    AclEntry.principal_type == USER,
                    AclEntry.role == "owner",
                )
            )
            owners: dict[UUID, set[UUID]] = {}
            for row in rows:
                owners.setdefault(row.resource_id, set()).add(row.principal_id)
            return owners

    async def co_members(self, user_id: UUID) -> set[UUID]:
        """`user_id` and every account sharing a workspace with it (stored roles)."""
        mine, theirs = aliased(AclEntry), aliased(AclEntry)
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(theirs.principal_id)
                .join(
                    mine,
                    (mine.resource_type == theirs.resource_type)
                    & (mine.resource_id == theirs.resource_id),
                )
                .where(
                    mine.resource_type == WORKSPACE,
                    mine.principal_type == USER,
                    mine.principal_id == user_id,
                    theirs.principal_type == USER,
                )
                .distinct()
            )
            return {user_id, *rows.scalars()}

    async def workspaces_with_members(self) -> set[UUID]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AclEntry.resource_id).where(AclEntry.resource_type == WORKSPACE).distinct()
            )
            return set(rows.scalars())

    async def grant(self, workspace_id: UUID, user_id: UUID, role: Role) -> None:
        """Adds the member, or changes their role. Refuses to remove the last owner."""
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

    async def suspend(self, workspace_id: UUID) -> list[UUID]:
        """The workspace is deleted: its members lose their roles. Returns them."""
        async with self._engine.begin() as conn:
            rows = await conn.execute(
                update(AclEntry)
                .where(AclEntry.resource_type == WORKSPACE, AclEntry.resource_id == workspace_id)
                .values(resource_type=DELETED_WORKSPACE)
                .returning(AclEntry.principal_id)
            )
            return list(rows.scalars())

    async def resume(self, workspace_id: UUID, existing: Collection[UUID]) -> list[Membership]:
        """The workspace is restored: its members still among `existing` get their roles
        back; the entries of the others are dropped."""
        async with self._engine.begin() as conn:
            suspended = (
                AclEntry.resource_type == DELETED_WORKSPACE,
                AclEntry.resource_id == workspace_id,
            )
            await conn.execute(
                delete(AclEntry).where(*suspended, AclEntry.principal_id.not_in(list(existing)))
            )
            rows = await conn.execute(
                update(AclEntry)
                .where(*suspended)
                .values(resource_type=WORKSPACE)
                .returning(AclEntry.principal_id, AclEntry.role)
            )
            return [
                Membership(workspace_id, row.principal_id, cast(Role, row.role)) for row in rows
            ]

    async def suspended_members(self, workspace_id: UUID) -> list[Membership]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AclEntry.principal_id, AclEntry.role)
                .where(
                    AclEntry.resource_type == DELETED_WORKSPACE,
                    AclEntry.resource_id == workspace_id,
                    AclEntry.principal_type == USER,
                )
                .order_by(AclEntry.created_at)
            )
            return [
                Membership(workspace_id, row.principal_id, cast(Role, row.role)) for row in rows
            ]

    async def drop_workspace(self, workspace_id: UUID) -> None:
        """The workspace is erased for good: its entries go with it."""
        async with self._engine.begin() as conn:
            await conn.execute(
                delete(AclEntry).where(
                    AclEntry.resource_type.in_((WORKSPACE, DELETED_WORKSPACE)),
                    AclEntry.resource_id == workspace_id,
                )
            )

    async def _ensure_other_owner(
        self, conn: AsyncConnection, workspace_id: UUID, user_id: UUID
    ) -> None:
        """Refuses when nobody else could manage the workspace: a disabled account does not
        count (#900)."""
        rows = await conn.execute(
            select(AclEntry.principal_id).where(
                AclEntry.resource_type == WORKSPACE,
                AclEntry.resource_id == workspace_id,
                AclEntry.role == "owner",
            )
        )
        owners = set(rows.scalars())
        if user_id in owners and not await self._active(conn, owners - {user_id}):
            raise LastOwner("The workspace must keep at least one owner")
