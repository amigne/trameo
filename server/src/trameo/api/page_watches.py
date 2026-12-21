"""Watched pages (#89): changes by others to a page someone watches become a
notification, one per page and hour while it is unread.

The dispatcher reads the stored updates from a cursor kept in the database, like the page
triggers of automations: a restart resumes where it stopped. A page's content changes
with its document; its title, icon, properties, tags and place with the workspace's
root document, whose updates name the pages they changed.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING
from uuid import UUID

from trameo.api.page_triggers import ROOT_PREFIX, _ancestors
from trameo.core.notify import Event
from trameo.documents.tree import read_tree
from trameo.notifications import PAGE_CHANGED
from trameo.sync.store import EditedUpdate
from trameo.workspaces.service import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

logger = logging.getLogger(__name__)

CURSOR = "page_watches"
POLL = 5.0


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


class PageWatchers:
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
                logger.exception("watched pages: the dispatcher failed")
            await asyncio.sleep(self._poll)

    async def _changed(self, updates: list[EditedUpdate]) -> set[tuple[UUID, UUID, UUID]]:
        """(workspace, page, author) of what these updates changed."""
        out: set[tuple[UUID, UUID, UUID]] = set()
        contents: dict[UUID, set[UUID]] = {}
        for update in updates:
            if update.doc_id.startswith(ROOT_PREFIX):
                workspace_id = _uuid(update.doc_id.removeprefix(ROOT_PREFIX))
                if workspace_id is None or not isinstance(update.touched, dict):
                    continue
                for entry in update.touched:
                    page_id = _uuid(entry)
                    if page_id is not None:
                        out.add((workspace_id, page_id, update.author_id))
                continue
            page_id = _uuid(update.doc_id)
            if page_id is not None:
                contents.setdefault(page_id, set()).add(update.author_id)
        pages = await self.services.documents.get_pages(list(contents))
        for page_id, authors in contents.items():
            page = pages.get(page_id)
            if page is not None:
                out.update((page.workspace_id, page_id, author) for author in authors)
        return out

    async def dispatch_due(self, limit: int = 500) -> int:
        """Notifies the changes after the cursor; returns how many updates the cursor went
        past (0: nothing more to read for now)."""
        automations = self.services.automations
        store = self.services.store
        position = await automations.cursor(CURSOR, store.last_id)
        # Not past an update still being written (#550).
        upto = await store.settled_upto(position)
        updates = await store.edits_since(position, limit, upto)
        if updates:
            try:
                await self._dispatch(await self._changed(updates))
            except Exception:
                logger.exception("watched pages: changes up to %s not notified", updates[-1].id)
        # Every update up to `upto` is read when fewer than `limit` came back.
        done = upto if len(updates) < limit else updates[-1].id
        if done > position:
            await automations.set_cursor(CURSOR, done)
        return done - position

    async def _dispatch(self, changed: set[tuple[UUID, UUID, UUID]]) -> None:
        notifications = self.services.notifications
        trees: dict[UUID, dict[UUID, object]] = {}
        events: list[Event] = []
        for workspace_id, page_id, author_id in sorted(changed, key=str):
            if workspace_id not in trees:
                root = await self.services.load_doc(root_doc_id(workspace_id))
                trees[workspace_id] = {n.id: n for n in read_tree(root)}
            nodes = trees[workspace_id]
            node = nodes.get(page_id)
            if node is None or getattr(node, "template", False):
                continue
            ancestors = [UUID(a) for a in _ancestors(nodes, page_id)]  # type: ignore[arg-type]
            users = await notifications.watchers(workspace_id, page_id, ancestors)
            users.discard(author_id)
            if users:
                events.append(
                    Event(
                        PAGE_CHANGED,
                        users,
                        actor_id=str(author_id),
                        page_id=page_id,
                        group_key=str(page_id),
                    )
                )
        if events:
            await notifications.notify(events)
