"""Service public du module workspaces."""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.workspaces.models import Workspace

DEFAULT_WORKSPACE_NAME = "Mon espace"

# Identifiant du document Yjs racine d'un espace (arborescence des pages).
_ROOT_PREFIX = "space-"
_ROOT_PATTERN = re.compile(
    r"^space-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$"
)

# Clé du verrou consultatif qui sérialise la création de l'espace par défaut.
_DEFAULT_LOCK = 0x7472_616D_656F_0002


def root_doc_id(workspace_id: UUID) -> str:
    return f"{_ROOT_PREFIX}{workspace_id}"


def parse_root_doc_id(doc_id: str) -> UUID | None:
    """L'espace dont `doc_id` est le document racine, ou None si c'en est un autre."""
    match = _ROOT_PATTERN.match(doc_id)
    return UUID(match.group(1)) if match else None


@dataclass(frozen=True, slots=True)
class WorkspaceInfo:
    id: UUID
    name: str

    @property
    def root_doc_id(self) -> str:
        return root_doc_id(self.id)


class WorkspaceService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def list(self) -> list[WorkspaceInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(Workspace.id, Workspace.name).order_by(Workspace.created_at, Workspace.id)
            )
            return [WorkspaceInfo(row.id, row.name) for row in rows]

    async def ensure_default(self) -> WorkspaceInfo:
        """Crée l'espace par défaut s'il n'existe aucun espace. Sûr avec plusieurs processus."""
        async with self._engine.begin() as conn:
            await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _DEFAULT_LOCK})
            row = (
                await conn.execute(
                    select(Workspace.id, Workspace.name)
                    .order_by(Workspace.created_at, Workspace.id)
                    .limit(1)
                )
            ).first()
            if row is not None:
                return WorkspaceInfo(row.id, row.name)
            created = (
                await conn.execute(
                    insert(Workspace)
                    .values(name=DEFAULT_WORKSPACE_NAME)
                    .returning(Workspace.id, Workspace.name)
                )
            ).one()
            return WorkspaceInfo(created.id, created.name)
