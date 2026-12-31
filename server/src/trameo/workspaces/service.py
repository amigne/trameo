"""Public service of the workspaces module."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.core.errors import UserError
from trameo.core.page_width import DEFAULT_PAGE_WIDTH, PageWidth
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
    home_page_id: UUID | None = None
    default_page_width: PageWidth = DEFAULT_PAGE_WIDTH

    @property
    def root_doc_id(self) -> str:
        return root_doc_id(self.id)

    @property
    def personal(self) -> bool:
        return self.personal_owner_id is not None


@dataclass(frozen=True, slots=True)
class DeletedWorkspace:
    id: UUID
    name: str
    deleted_at: datetime
    deleted_by: UUID | None


_COLUMNS = (
    Workspace.id,
    Workspace.name,
    Workspace.personal_owner_id,
    Workspace.home_page_id,
    Workspace.default_page_width,
)
# Deleted workspaces (#42) are hidden from every reading but those that name them.
_LIVE = Workspace.deleted_at.is_(None)


def _info(row: object) -> WorkspaceInfo:
    return WorkspaceInfo(*row)  # type: ignore[misc]


class WorkspaceService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def list_all(self, *, include_deleted: bool = False) -> list[WorkspaceInfo]:
        query = select(*_COLUMNS).order_by(Workspace.created_at, Workspace.id)
        if not include_deleted:
            query = query.where(_LIVE)
        async with self._engine.connect() as conn:
            return [_info(row) for row in await conn.execute(query)]

    async def get(self, workspace_id: UUID) -> WorkspaceInfo | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(*_COLUMNS).where(Workspace.id == workspace_id, _LIVE))
            ).first()
            return None if row is None else _info(row)

    async def personal_of(self, user_id: UUID) -> WorkspaceInfo | None:
        """The personal workspace of an account, the oldest should there be several."""
        query = (
            select(*_COLUMNS)
            .where(Workspace.personal_owner_id == user_id, _LIVE)
            .order_by(Workspace.created_at, Workspace.id)
            .limit(1)
        )
        async with self._engine.connect() as conn:
            row = (await conn.execute(query)).first()
            return None if row is None else _info(row)

    async def get_many(self, ids: list[UUID]) -> dict[UUID, WorkspaceInfo]:
        if not ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(*_COLUMNS).where(Workspace.id.in_(ids), _LIVE))
            return {row.id: _info(row) for row in rows}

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
                    .where(Workspace.id == workspace_id, _LIVE)
                    .values(name=value)
                    .returning(*_COLUMNS)
                )
            ).first()
            return None if row is None else _info(row)

    async def set_home(self, workspace_id: UUID, page_id: UUID | None) -> WorkspaceInfo | None:
        """Chooses the page Home opens (#99), or clears it."""
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    update(Workspace)
                    .where(Workspace.id == workspace_id, _LIVE)
                    .values(home_page_id=page_id)
                    .returning(*_COLUMNS)
                )
            ).first()
            return None if row is None else _info(row)

    async def set_page_width(self, workspace_id: UUID, width: PageWidth) -> WorkspaceInfo | None:
        """Chooses the width of the pages created from now on (#1039)."""
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    update(Workspace)
                    .where(Workspace.id == workspace_id, _LIVE)
                    .values(default_page_width=width)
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

    async def mark_deleted(self, workspace_id: UUID, by: UUID) -> bool:
        """Deletes a shared workspace (#42); it stays restorable until `remove`."""
        async with self._engine.begin() as conn:
            result = await conn.execute(
                update(Workspace)
                .where(
                    Workspace.id == workspace_id,
                    Workspace.personal_owner_id.is_(None),
                    _LIVE,
                )
                .values(deleted_at=datetime.now(UTC), deleted_by=by)
            )
            return bool(result.rowcount)

    async def restore(self, workspace_id: UUID) -> WorkspaceInfo | None:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    update(Workspace)
                    .where(
                        Workspace.id == workspace_id,
                        Workspace.deleted_at.is_not(None),
                        Workspace.erasing_at.is_(None),
                    )
                    .values(deleted_at=None, deleted_by=None)
                    .returning(*_COLUMNS)
                )
            ).first()
            return None if row is None else _info(row)

    async def start_erasing(self, workspace_id: UUID, before: datetime) -> bool:
        """Holds a workspace deleted before `before` for its erasure: it can no longer be
        restored. False if it was restored meanwhile, even if it was deleted again since."""
        async with self._engine.begin() as conn:
            result = await conn.execute(
                update(Workspace)
                .where(Workspace.id == workspace_id, Workspace.deleted_at < before)
                .values(erasing_at=func.coalesce(Workspace.erasing_at, func.now()))
            )
            return bool(result.rowcount)

    async def deleted(self, *, before: datetime | None = None) -> list[DeletedWorkspace]:
        """Deleted workspaces that can be restored, most recent first. With `before`: those
        to erase, deleted before it, the erasures cut short included."""
        query = (
            select(Workspace.id, Workspace.name, Workspace.deleted_at, Workspace.deleted_by)
            .where(Workspace.deleted_at.is_not(None))
            .order_by(Workspace.deleted_at.desc(), Workspace.id)
        )
        if before is not None:
            query = query.where(Workspace.deleted_at < before)
        else:
            query = query.where(Workspace.erasing_at.is_(None))
        async with self._engine.connect() as conn:
            return [
                DeletedWorkspace(row.id, row.name, row.deleted_at, row.deleted_by)
                for row in await conn.execute(query)
            ]

    async def remove(self, workspace_id: UUID) -> bool:
        """Erases a deleted workspace for good, with its pages, tags and files."""
        async with self._engine.begin() as conn:
            result = await conn.execute(
                delete(Workspace).where(
                    Workspace.id == workspace_id, Workspace.deleted_at.is_not(None)
                )
            )
            return bool(result.rowcount)
