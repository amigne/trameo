"""Keeps the `page_links` projection up to date from the Yjs documents (#98, ADR 0056).

- a change of a **page document** re-reads its content links (and, for a database, the
  relations of its rows);
- a change of a **workspace root document** re-reads the relations of its pages;
- after each projection of a tree, and at startup, the documents whose links were never
  read (new, imported, restored pages; every page when the projection was added) are read
  from the store: that is also how the projection is first filled.

Bursts of changes (typing) are grouped: one read per document every `delay` seconds.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pycrdt import Doc

from trameo.links.service import FoundLink, LinkService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LinkReaders:
    """Readers of the documents (`trameo.documents.page_links`), given by the application:
    the document formats belong to the documents module."""

    # Links of a page's document: its content, and the relations of its rows.
    page: Callable[[UUID, Doc[Any]], Sequence[FoundLink]]
    # Links of a workspace root document: the relations of its pages.
    root: Callable[[Doc[Any]], Sequence[FoundLink]]
    # Id of the root document of a workspace.
    root_doc_id: Callable[[UUID], str]


@dataclass(eq=False)
class LinkProjector:
    service: LinkService
    readers: LinkReaders
    # Workspace of a page, from the tree projection.
    workspace_of: Callable[[UUID], Awaitable[UUID | None]]
    # A document as stored (or as held in memory by the sync hub).
    load: Callable[[str], Awaitable[Doc[Any]]]
    delay: float = 2.0
    _docs: dict[tuple[str, UUID], Doc[Any]] = field(default_factory=dict)
    _tasks: dict[tuple[str, UUID], asyncio.Task[None]] = field(default_factory=dict)
    _catching_up: set[UUID | None] = field(default_factory=set)
    _background: set[asyncio.Task[int]] = field(default_factory=set)

    def notify_page(self, page_id: UUID, doc: Doc[Any]) -> None:
        self._notify(("page", page_id), doc)

    def notify_root(self, workspace_id: UUID, doc: Doc[Any]) -> None:
        self._notify(("root", workspace_id), doc)

    def _notify(self, key: tuple[str, UUID], doc: Doc[Any]) -> None:
        self._docs[key] = doc
        if key not in self._tasks:
            self._tasks[key] = asyncio.create_task(self._run(key))

    async def _run(self, key: tuple[str, UUID]) -> None:
        try:
            await asyncio.sleep(self.delay)
            doc = self._docs.pop(key, None)
            if doc is not None:
                await self._project(key, doc)
        except Exception:
            logger.exception("links: reading %s %s failed", *key)
        finally:
            self._tasks.pop(key, None)
            # Changed while it was read: read again.
            if key in self._docs:
                self._tasks[key] = asyncio.create_task(self._run(key))

    async def _project(self, key: tuple[str, UUID], doc: Doc[Any]) -> None:
        kind, origin = key
        if kind == "root":
            await self.service.replace(origin, origin, self.readers.root(doc))
            return
        workspace_id = await self.workspace_of(origin)
        if workspace_id is None:
            # Not in a tree yet: read by the catch-up once it is.
            return
        await self.service.replace(origin, workspace_id, self.readers.page(origin, doc))

    async def catch_up(self, workspace_id: UUID | None = None) -> int:
        """Reads the documents whose links were never read (of one workspace, or all).
        Returns their number."""
        if workspace_id in self._catching_up:
            return 0
        self._catching_up.add(workspace_id)
        try:
            missing = await self.service.unprojected(workspace_id)
            for item in missing:
                try:
                    if item.page_id is None:
                        doc = await self.load(self.readers.root_doc_id(item.workspace_id))
                        await self._project(("root", item.workspace_id), doc)
                    else:
                        doc = await self.load(str(item.page_id))
                        await self._project(("page", item.page_id), doc)
                except Exception:
                    logger.exception("links: reading %s failed", item.page_id or item.workspace_id)
            return len(missing)
        finally:
            self._catching_up.discard(workspace_id)

    def start_catch_up(self, workspace_id: UUID | None = None) -> None:
        """`catch_up` in the background."""
        task = asyncio.create_task(self.catch_up(workspace_id))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def flush(self) -> None:
        """Waits for the pending reads (end of the process, tests)."""
        while self._tasks or self._background:
            await asyncio.gather(*self._tasks.values(), *self._background, return_exceptions=True)
            # A turn for the loop: a done task leaves the set through a callback, and
            # `gather` over done tasks does not yield (#486).
            await asyncio.sleep(0)
