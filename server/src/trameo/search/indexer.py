"""Keeps the search index up to date from the Yjs documents (ADR 0021).

- a change of a **page document** re-reads its content (and, for a database, the values of
  its rows);
- a change of a **workspace root document** re-reads the properties and tags of its pages;
- after each projection of a tree, pages whose content was never indexed (new, imported,
  restored) are read from the store: that is also how the index is first filled;
- the text of a page includes the synced blocks it shows (ADR 0028): when the text of a
  synced content changes, the pages that show it are read again;
- the text of a row includes the template of its database, filled with its values (#347):
  the rows are read again when their values, their name or the template change.

Bursts of changes (typing) are grouped: one read per document every `delay` seconds.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pycrdt import Doc

from trameo.core.debounce import Debouncer
from trameo.core.errors import unexpected
from trameo.core.lru import Lru
from trameo.search.service import IndexedProps, SearchService

logger = logging.getLogger(__name__)

# What the indexer remembers between two readings (#577): the template rows of this many
# workspaces, the values of this many database rows.
SHOWN_WORKSPACES = 256
KEPT_ROWS = 200_000

People = Callable[[UUID], Awaitable[Mapping[str, str]]]
LoadDoc = Callable[[str], Awaitable[Doc[Any]]]


@dataclass(frozen=True, slots=True)
class IndexedBody:
    """Text of a page's content, and the synced contents it shows (ADR 0028)."""

    text: str
    synced_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class DocumentTexts:
    """Readers of the documents (`trameo.documents.search_text`), given by the application:
    the document formats belong to the documents module."""

    # Plain text of a page's content (synced blocks included).
    body: Callable[[UUID, Doc[Any]], Awaitable[IndexedBody]]
    # Properties and tags of every item of a root document (members: account id → name).
    root_props: Callable[[Doc[Any], Mapping[str, str]], Mapping[UUID, IndexedProps]]
    # Values of the rows of a database document; empty for an ordinary page.
    row_props: Callable[[Doc[Any], Mapping[str, str]], Mapping[UUID, str]]
    # Id of the root document of a workspace.
    root_doc_id: Callable[[UUID], str]
    # Rows showing a template, from a root document (#347, `row_template.template_rows`).
    template_rows: Callable[[Doc[Any]], Mapping[UUID, Any]] = lambda _root: {}
    # Effective AI level of every item of a root document (#699, `search_text.page_levels`).
    ai_levels: Callable[[Doc[Any]], Mapping[UUID, str]] = lambda _root: {}


@dataclass(eq=False)
class SearchIndexer:
    service: SearchService
    texts: DocumentTexts
    # Account id → name of the members of a workspace, for person values.
    people: People
    # Workspace of a page, from the tree projection.
    workspace_of: Callable[[UUID], Awaitable[UUID | None]]
    # A document as stored (or as held in memory by the sync hub).
    load: LoadDoc
    delay: float = 2.0
    # Documents to read again, by ("page" or "root", id); None: a page read from the store
    # (a page showing a changed synced content).
    _debouncer: Debouncer[tuple[str, UUID], Doc[Any] | None] = field(init=False)
    _catching_up: set[UUID | None] = field(default_factory=set)
    _background: set[asyncio.Task[int]] = field(default_factory=set)
    # Rows showing a template, by workspace, as last read from its root document (#347).
    # Bounded (#577): a workspace forgotten is read again from its root document.
    _shown: Lru[UUID, Mapping[UUID, Any]] = field(default_factory=lambda: Lru(SHOWN_WORKSPACES))
    # AI level of every item of a workspace, as last read: a change re-reads what shows it.
    _levels: Lru[UUID, Mapping[UUID, str]] = field(default_factory=lambda: Lru(SHOWN_WORKSPACES))
    # Values of the rows of each database, as last read: only rows whose values changed
    # are read again. Bounded by rows (#577): a database forgotten has all its rows read
    # again once.
    _row_values: Lru[UUID, Mapping[UUID, str]] = field(
        default_factory=lambda: Lru(KEPT_ROWS, weight=len)
    )

    def __post_init__(self) -> None:
        self._debouncer = Debouncer(self._index, lambda: self.delay)

    def notify_page(self, page_id: UUID, doc: Doc[Any]) -> None:
        self._debouncer.put(("page", page_id), doc)

    def notify_root(self, workspace_id: UUID, doc: Doc[Any]) -> None:
        self._debouncer.put(("root", workspace_id), doc)

    async def _index(self, key: tuple[str, UUID], doc: Doc[Any] | None) -> None:
        kind, origin = key
        try:
            if kind == "page":
                await self._index_page(
                    origin, doc if doc is not None else await self.load(str(origin))
                )
            elif doc is not None:
                await self._index_root(origin, doc)
        except Exception:
            logger.exception("search: indexing %s %s failed", kind, origin)

    async def _index_page(self, page_id: UUID, doc: Doc[Any]) -> None:
        values = self.texts.row_props(doc, {})
        rows_raw = bool(values)
        body = await self.texts.body(page_id, doc)
        written = await self.service.write_body(page_id, body.text, body.synced_ids)
        if written.synced:
            await self._refresh_orphans(await self.workspace_of(page_id))
        if written.text:
            # Pages showing this one as a synced block (ADR 0028). In a cycle, the texts
            # stop changing after one round.
            for showing in await self.service.showing(page_id):
                self._read_again(showing.page_id)
        workspace_id = await self.workspace_of(page_id)
        if workspace_id is None:
            return
        # Rows showing this page (a changed template), or rows of this database whose values
        # changed (#347).
        before = self._row_values.get(page_id)
        if rows_raw:
            self._row_values.put(page_id, values)
        for row_id in await self._showing_template(workspace_id, page_id, written.text):
            if row_id in values and before is not None and before.get(row_id) == values[row_id]:
                continue
            self._read_again(row_id)
        if rows_raw:
            people = await self.people(workspace_id)
            await self.service.write_rows(workspace_id, self.texts.row_props(doc, people))

    def _read_again(self, page_id: UUID) -> None:
        """From the store, unless a document already waits for this page."""
        self._debouncer.put_if_absent(("page", page_id), None)

    async def _showing_template(
        self, workspace_id: UUID, page_id: UUID, text_changed: bool
    ) -> list[UUID]:
        shown = self._shown.get(workspace_id)
        if shown is None:
            root = await self.load(self.texts.root_doc_id(workspace_id))
            shown = self._shown.put(workspace_id, self.texts.template_rows(root))
        return [
            row_id
            for row_id, item in shown.items()
            if item.database_id == page_id
            or (text_changed and (item.template_id == page_id or page_id in item.chain))
        ]

    async def _index_root(self, workspace_id: UUID, doc: Doc[Any]) -> None:
        people = await self.people(workspace_id)
        await self.service.write_props(workspace_id, self.texts.root_props(doc, people))
        # Rows whose name or template changed (#347).
        before = self._shown.get(workspace_id)
        shown = self._shown.put(workspace_id, self.texts.template_rows(doc))
        if before is not None:
            for row_id, item in shown.items():
                if before.get(row_id) != item:
                    self._read_again(row_id)
        # A page whose AI access changed: the pages that show it leave out, or add back,
        # what comes from it, so the workspace is read again (#699).
        before_levels = self._levels.get(workspace_id)
        levels = self._levels.put(workspace_id, self.texts.ai_levels(doc))
        if before_levels is not None and any(
            page_id in before_levels and before_levels[page_id] != level
            for page_id, level in levels.items()
        ):
            await self.service.stale_bodies(workspace_id)
            self.start_catch_up(workspace_id)
        # Pages deleted for good, contents registered: the orphans may change (#35).
        await self._refresh_orphans(workspace_id)

    async def _refresh_orphans(self, workspace_id: UUID | None) -> None:
        if workspace_id is not None:
            await self.service.refresh_orphans(workspace_id)

    async def catch_up(self, workspace_id: UUID | None = None) -> int:
        """Indexes the pages never indexed (of one workspace, or all). Their properties and
        row values may have been read before they reached the tree: the root documents and
        databases concerned are read again too. Returns the number of pages."""
        if workspace_id in self._catching_up:
            return 0
        self._catching_up.add(workspace_id)
        try:
            missing = await self.service.unindexed(workspace_id)
            for item in missing:
                try:
                    await self._index_page(item.page_id, await self.load(str(item.page_id)))
                except BaseException as exc:
                    if not unexpected(exc):
                        raise
                    logger.exception("search: indexing page %s failed", item.page_id)
            databases = {i.database_id for i in missing if i.database_id is not None}
            for database_id in databases - {i.page_id for i in missing}:
                try:
                    await self._index_page(database_id, await self.load(str(database_id)))
                except BaseException as exc:
                    if not unexpected(exc):
                        raise
                    logger.exception("search: indexing database %s failed", database_id)
            for ws in {i.workspace_id for i in missing}:
                try:
                    await self._index_root(ws, await self.load(self.texts.root_doc_id(ws)))
                except BaseException as exc:
                    if not unexpected(exc):
                        raise
                    logger.exception("search: indexing workspace %s failed", ws)
            return len(missing)
        finally:
            self._catching_up.discard(workspace_id)

    def start_catch_up(self, workspace_id: UUID | None = None) -> None:
        """`catch_up` in the background."""
        task = asyncio.create_task(self.catch_up(workspace_id))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def flush(self) -> None:
        """Waits for the pending indexing (end of the process, tests)."""
        await self._debouncer.flush(self._background)
