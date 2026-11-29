"""Service public du module documents : projection de l'arborescence en table."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pycrdt import Doc
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.documents.models import Page
from trameo.documents.tree import PageNode, effective_parents, read_tree

logger = logging.getLogger(__name__)


class DocumentService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def replace_tree(self, workspace_id: UUID, nodes: list[PageNode]) -> None:
        """Remplace la projection de l'arbre d'un espace."""
        parents = effective_parents(nodes)
        rows = [
            {
                "id": node.id,
                "workspace_id": workspace_id,
                "parent_id": parents[node.id],
                "position": node.order,
                "title": node.title,
                "icon": node.icon,
                "trashed_at": (
                    datetime.fromtimestamp(node.trashed_at_ms / 1000, UTC)
                    if node.trashed_at_ms is not None
                    else None
                ),
                "projected_at": datetime.now(UTC),
            }
            for node in nodes
        ]
        async with self._engine.begin() as conn:
            gone = delete(Page).where(Page.workspace_id == workspace_id)
            if rows:
                gone = gone.where(Page.id.not_in([row["id"] for row in rows]))
            await conn.execute(gone)
            if rows:
                stmt = insert(Page).values(rows)
                # Une page ne change jamais d'espace : on ne met à jour que dans le même espace.
                await conn.execute(
                    stmt.on_conflict_do_update(
                        index_elements=[Page.id],
                        set_={
                            key: stmt.excluded[key]
                            for key in (
                                "parent_id",
                                "position",
                                "title",
                                "icon",
                                "trashed_at",
                                "projected_at",
                            )
                        },
                        where=Page.workspace_id == stmt.excluded.workspace_id,
                    )
                )

    async def get_page(self, page_id: UUID) -> Page | None:
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(Page).where(Page.id == page_id))).first()
            return None if row is None else Page(**row._mapping)

    async def list_pages(self, workspace_id: UUID) -> list[Page]:
        async with self._engine.connect() as conn:
            result = await conn.execute(
                select(Page)
                .where(Page.workspace_id == workspace_id)
                # Clés d'ordre fractionnaire : comparaison octet par octet, pas linguistique.
                .order_by(Page.position.collate("C"), Page.id)
            )
            return [Page(**row._mapping) for row in result]


class TreeProjector:
    """Recalcule la projection d'un espace peu après chaque changement de son arbre.

    Les rafales de mises à jour (frappe d'un titre) sont regroupées : une seule écriture
    par espace et par fenêtre de `delay` secondes.
    """

    def __init__(self, service: DocumentService, delay: float = 0.3) -> None:
        self._service = service
        self._delay = delay
        # Appelé après chaque projection écrite (réévaluer les droits en attente, par exemple).
        self.on_projected: Callable[[UUID], Awaitable[None]] | None = None
        self._pending: dict[UUID, Doc[Any]] = {}
        self._tasks: dict[UUID, asyncio.Task[None]] = {}

    def notify(self, workspace_id: UUID, doc: Doc[Any]) -> None:
        self._pending[workspace_id] = doc
        if workspace_id not in self._tasks:
            self._tasks[workspace_id] = asyncio.create_task(self._run(workspace_id))

    async def _run(self, workspace_id: UUID) -> None:
        try:
            await asyncio.sleep(self._delay)
            projected = await self._project(workspace_id)
        finally:
            self._tasks.pop(workspace_id, None)
        # Hors de la tâche enregistrée : le rappel peut appeler `flush` sans s'attendre lui-même.
        if projected and self.on_projected is not None:
            try:
                await self.on_projected(workspace_id)
            except Exception:
                logger.exception("rappel après projection de l'espace %s", workspace_id)

    async def _project(self, workspace_id: UUID) -> bool:
        doc = self._pending.pop(workspace_id, None)
        if doc is None:
            return False
        # Lecture synchrone : aucune mise à jour ne peut s'intercaler.
        nodes = read_tree(doc)
        try:
            await self._service.replace_tree(workspace_id, nodes)
        except Exception:
            logger.exception("projection de l'arbre de l'espace %s impossible", workspace_id)
            return False
        return True

    def pending(self, workspace_id: UUID) -> bool:
        return workspace_id in self._tasks

    async def flush(self) -> None:
        """Attend les projections en attente (arrêt du processus, tests)."""
        while self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)
