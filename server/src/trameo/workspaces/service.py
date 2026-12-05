"""Public service of the workspaces module."""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.core.errors import UserError
from trameo.workspaces.models import Workspace

MAX_NAME = 200

# Id of the root Yjs document of a workspace (tree of the pages).
_ROOT_PREFIX = "space-"
_ROOT_PATTERN = re.compile(
    r"^space-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$"
)


class InvalidWorkspaceName(UserError, ValueError):
    code = "invalid_name"


def root_doc_id(workspace_id: UUID) -> str:
    return f"{_ROOT_PREFIX}{workspace_id}"


def parse_root_doc_id(doc_id: str) -> UUID | None:
    """The workspace whose root document is `doc_id`, or None if it is another one."""
    match = _ROOT_PATTERN.match(doc_id)
    return UUID(match.group(1)) if match else None


def normalize_workspace_name(name: str) -> str:
    value = " ".join(name.split())
    if not value or len(value) > MAX_NAME:
        raise InvalidWorkspaceName(f"The name must have 1 to {MAX_NAME} characters", max=MAX_NAME)
    return value


@dataclass(frozen=True, slots=True)
class WorkspaceInfo:
    id: UUID
    name: str
    personal_owner_id: UUID | None = None

    @property
    def root_doc_id(self) -> str:
        return root_doc_id(self.id)

    @property
    def personal(self) -> bool:
        return self.personal_owner_id is not None


_COLUMNS = (Workspace.id, Workspace.name, Workspace.personal_owner_id)


def _info(row: object) -> WorkspaceInfo:
    return WorkspaceInfo(row.id, row.name, row.personal_owner_id)  # type: ignore[attr-defined]


class WorkspaceService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def list_all(self) -> list[WorkspaceInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(*_COLUMNS).order_by(Workspace.created_at, Workspace.id)
            )
            return [_info(row) for row in rows]

    async def get(self, workspace_id: UUID) -> WorkspaceInfo | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(*_COLUMNS).where(Workspace.id == workspace_id))
            ).first()
            return None if row is None else _info(row)

    async def get_many(self, ids: list[UUID]) -> dict[UUID, WorkspaceInfo]:
        if not ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(*_COLUMNS).where(Workspace.id.in_(ids)))
            return {row.id: _info(row) for row in rows}

    async def personal_of(self, user_id: UUID) -> WorkspaceInfo | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(*_COLUMNS).where(Workspace.personal_owner_id == user_id))
            ).first()
            return None if row is None else _info(row)

    async def create(self, name: str, *, personal_owner_id: UUID | None = None) -> WorkspaceInfo:
        value = normalize_workspace_name(name)
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    insert(Workspace)
                    .values(name=value, personal_owner_id=personal_owner_id)
                    .returning(*_COLUMNS)
                )
            ).one()
            return _info(row)

    async def rename(self, workspace_id: UUID, name: str) -> WorkspaceInfo | None:
        value = normalize_workspace_name(name)
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    update(Workspace)
                    .where(Workspace.id == workspace_id)
                    .values(name=value)
                    .returning(*_COLUMNS)
                )
            ).first()
            return None if row is None else _info(row)

    async def make_personal(self, workspace_id: UUID, user_id: UUID) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                update(Workspace)
                .where(Workspace.id == workspace_id)
                .values(personal_owner_id=user_id)
            )

    async def make_shared(self, workspace_id: UUID) -> None:
        """A personal workspace whose account is deleted becomes a shared one (#39)."""
        async with self._engine.begin() as conn:
            await conn.execute(
                update(Workspace).where(Workspace.id == workspace_id).values(personal_owner_id=None)
            )
