"""Page triggers of automations (#247, ADR 0044): pages created, properties changed.

The dispatcher reads the stored updates that changed properties or created entries, from
a cursor kept in the database, and starts the automations they concern. A restart
resumes from the cursor; a change already dispatched starts nothing again (each run keeps
the key of the change that started it).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING, Any
from uuid import UUID

from trameo.automations.catalog import PAGE_CREATED, PROPERTY_CHANGED
from trameo.core.actor import Acting
from trameo.documents.properties import PROP_PREFIX, read_properties
from trameo.documents.tree import PageNode, read_tree
from trameo.sync.store import ChangedUpdate
from trameo.workspaces.service import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

logger = logging.getLogger(__name__)

CURSOR = "page_triggers"
POLL = 2.0
ROOT_PREFIX = root_doc_id(UUID(int=0)).removesuffix(str(UUID(int=0)))


def _ancestors(nodes: dict[UUID, PageNode], page_id: UUID) -> list[str]:
    out: list[str] = []
    current = nodes[page_id].parent_id if page_id in nodes else None
    while current is not None and str(current) not in out:
        out.append(str(current))
        current = nodes[current].parent_id if current in nodes else None
    return out


def _shown(value: Any, options: dict[str, str]) -> Any:
    """A stored value as people see it: option ids replaced by their names."""
    if isinstance(value, list):
        return [_shown(v, options) for v in value]
    if isinstance(value, str) and value in options:
        return options[value]
    return value


class PageTriggers:
    def __init__(self, services: Services, poll: float = POLL) -> None:
        self.services = services
        self._poll = poll
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                while await self.dispatch_due():
                    pass
            except Exception:
                logger.exception("automations: the page triggers failed")
            await asyncio.sleep(self._poll)

    async def dispatch_due(self, limit: int = 200) -> int:
        """Dispatches the stored changes after the cursor; returns how many updates the cursor
        went past (0: nothing more to read for now)."""
        automations = self.services.automations
        store = self.services.store
        position = await automations.cursor(CURSOR, store.last_id)
        # Not past an update still being written (#550).
        upto = await store.settled_upto(position)
        updates = await store.changes_since(position, limit, upto)
        for update in updates:
            try:
                await self._dispatch(update)
            except Exception:
                logger.exception("automations: change %s not dispatched", update.id)
            await automations.set_cursor(CURSOR, update.id)
        # Every update up to `upto` is read when fewer than `limit` came back.
        done = upto if len(updates) < limit else updates[-1].id
        if done > position:
            await automations.set_cursor(CURSOR, done)
        return done - position

    async def _workspace(self, doc_id: str) -> UUID | None:
        if doc_id.startswith(ROOT_PREFIX):
            return UUID(doc_id.removeprefix(ROOT_PREFIX))
        try:
            page = await self.services.documents.get_page(UUID(doc_id))
        except ValueError:
            return None
        return page.workspace_id if page is not None else None

    async def _source(self, update: ChangedUpdate) -> Acting | None:
        if update.automation_run_id is None or update.automation_id is None:
            return None
        run = await self.services.automations.get_run(update.automation_run_id)
        return Acting(run.acting_id, update.automation_id, run.id, run.depth)

    async def _dispatch(self, update: ChangedUpdate) -> None:
        if not isinstance(update.changes, dict):
            return
        workspace_id = await self._workspace(update.doc_id)
        if workspace_id is None:
            return
        root = await self.services.load_doc(root_doc_id(workspace_id))
        nodes = {n.id: n for n in read_tree(root)}
        properties = {p.id: p for p in read_properties(root)}
        source = await self._source(update)
        dispatch = self.services.automations.dispatch

        for raw_id, fields in (update.changes.get("created") or {}).items():
            page_id = UUID(raw_id)
            node = nodes.get(page_id)
            if fields.get("template") is True or (node is not None and node.template):
                continue
            await dispatch(
                workspace_id,
                PAGE_CREATED,
                {
                    "page_id": raw_id,
                    "title": node.title if node is not None else str(fields.get("title") or ""),
                    "parent_id": fields.get("parent"),
                    "kind": fields.get("kind"),
                    "ancestors": _ancestors(nodes, page_id),
                },
                update.author_id,
                source=source,
                key=f"{update.id}:{raw_id}",
            )

        for raw_id, values in (update.changes.get("props") or {}).items():
            page_id = UUID(raw_id)
            node = nodes.get(page_id)
            if node is not None and node.template:
                continue
            for field, (before, after) in values.items():
                property_id = field.removeprefix(PROP_PREFIX)
                found = properties.get(property_id)
                options = {o.id: o.name for o in found.options} if found is not None else {}
                await dispatch(
                    workspace_id,
                    PROPERTY_CHANGED,
                    {
                        "page_id": raw_id,
                        "title": node.title if node is not None else "",
                        "property_id": property_id,
                        "property": found.name if found is not None else "",
                        "before": _shown(before, options),
                        "after": _shown(after, options),
                        "ancestors": _ancestors(nodes, page_id),
                    },
                    update.author_id,
                    source=source,
                    key=f"{update.id}:{raw_id}:{property_id}",
                )
