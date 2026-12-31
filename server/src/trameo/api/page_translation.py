"""Translations of pages, shown in place of the page and never written into it (ADR 0063).

- What is translated is the page as its readers see it: its title, its description and its
  content, with the synced blocks and the row template it shows. Its digest is the
  condition of every read of a stored translation: a change of any of them expires it.
- A page showing content its AI access does not cover (#112, #670) is refused: a
  translation is whole, or is not made.
- What the page draws from elsewhere (views of databases, lists of pages, titles of links)
  is not in the translation: the application draws it live, as in the page.
"""

import asyncio
import base64
import hashlib
import logging
import weakref
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pycrdt import Doc, XmlFragment

from trameo.ai import KeyInfo
from trameo.ai.translation import (
    StoredTranslation,
    TranslationStore,
    batches,
    translation_answers,
)
from trameo.api import ai_context
from trameo.api.bootstrap import Services
from trameo.blocks import Node, fragment_to_json
from trameo.blocks.content import write_fragment
from trameo.blocks.markdown import stable_json
from trameo.blocks.synced import MAX_CHARS, MAX_NODES, node_weight
from trameo.blocks.translation import (
    Segment,
    flattened,
    joined,
    rebuilt,
    segments_of,
    single_runs,
    translated,
)
from trameo.core.periodic import PeriodicTask
from trameo.documents import CONTENT
from trameo.documents.models import Page
from trameo.documents.page_lists import PAGE_LIST
from trameo.documents.properties import root_entry
from trameo.documents.row_template import TEMPLATE_CONTENT
from trameo.workspaces import root_doc_id

logger = logging.getLogger(__name__)

# Changed when the same page would no longer give the same translation: the stored ones expire.
FORMAT = "1"
CONTAINERS = frozenset({"syncedBlock", TEMPLATE_CONTENT})
# Characters of a page that can be translated.
MAX_TRANSLATED = 400_000

# Seconds between two clean-ups of the expired translations, and before the first one.
PERIOD = 24 * 3600.0
FIRST_DELAY = 600.0

# One translation at a time for a page and a language: whoever waited gets the stored one.
_locks: weakref.WeakValueDictionary[tuple[UUID, str], asyncio.Lock] = weakref.WeakValueDictionary()


def lock_of(page_id: UUID, language: str) -> asyncio.Lock:
    lock = _locks.get((page_id, language))
    if lock is None:
        lock = _locks[page_id, language] = asyncio.Lock()
    return lock


class Untranslatable(Exception):
    """Why a page cannot be translated: `page_restricted`, `page_too_long`, `page_empty`
    or `translation_incomplete`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Source:
    """A page as its readers see it."""

    title: str
    description: str
    content: Node
    digest: str


def _without_lists(node: Node) -> Node:
    """The lists of pages as stored: what they show belongs to other pages."""
    if node.get("type") == PAGE_LIST:
        attrs = {k: v for k, v in (node.get("attrs") or {}).items() if k != "items"}
        return {**node, "attrs": attrs}
    children = node.get("content")
    return {**node, "content": [_without_lists(c) for c in children]} if children else node


async def _expanded(services: Services, page: Page, levels: tuple[str, ...] | None) -> Node:
    doc = await services.load_doc(str(page.id))
    content: Node = fragment_to_json(doc.get(CONTENT, type=XmlFragment))
    expand = services.page_expander(page.workspace_id, levels)
    return _without_lists(await expand(content, page.id))


async def source_of(services: Services, page: Page) -> Source:
    """The page as it is now."""
    root = await services.load_doc(root_doc_id(page.workspace_id))
    entry = root_entry(root, page.id)
    title = str(entry.get("title") or "") if entry is not None else page.title
    raw = entry.get("description") if entry is not None else None
    description = raw if isinstance(raw, str) else ""
    content = await _expanded(services, page, None)
    digest = hashlib.sha256(
        stable_json([FORMAT, title, description, content]).encode("utf-8", "surrogatepass")
    ).hexdigest()
    return Source(title, description, content, digest)


async def check_whole(services: Services, page: Page, source: Source, local: bool) -> None:
    """Refuses a page that cannot be translated in full by this model."""
    nodes, chars = node_weight(source.content)
    if nodes >= MAX_NODES or chars >= min(MAX_CHARS, MAX_TRANSLATED):
        raise Untranslatable("page_too_long")
    if await _expanded(services, page, ai_context.levels_for(local)) != source.content:
        raise Untranslatable("page_restricted")


def kept_for(key: KeyInfo, user_id: UUID) -> UUID | None:
    """Who a translation is kept for: every reader, unless the person chose the address of
    the model themselves. They could make it answer anything in the name of the page."""
    return user_id if key.level == "personal" and key.custom_url else None


@dataclass(eq=False)
class PageTranslator:
    """Translates one page: `ask` sends one request to the model and returns its answer."""

    services: Services
    source: Source
    ask: Callable[[list[tuple[int, str]]], Awaitable[str]]
    _segments: list[Segment] = field(init=False)
    _body: Node = field(init=False)
    _answers: dict[int, str | list[Node]] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        self._body = flattened(self.source.content, CONTAINERS)
        heads = [
            Segment((), name, _escaped(text))
            for name, text in (
                ("title", self.source.title),
                ("description", self.source.description),
            )
            if any(c.isalpha() for c in text)
        ]
        self._heads = len(heads)
        self._segments = [*heads, *segments_of(self._body, self.services.blocks)]
        if not self._segments:
            raise Untranslatable("page_empty")

    @property
    def texts(self) -> dict[int, str]:
        """The texts still to translate, by number."""
        return {
            number: segment.text
            for number, segment in enumerate(self._segments, 1)
            if number not in self._answers
        }

    @property
    def total(self) -> int:
        return len(self._segments)

    @property
    def done(self) -> int:
        return len(self._answers)

    async def first_pass(self, batch: list[tuple[int, str]]) -> None:
        for number, text in translation_answers(await self.ask(batch), dict(batch)).items():
            value = translated(self._segments[number - 1], text)
            if value is not None:
                self._answers[number] = value

    async def run_by_run(self, number: int) -> None:
        """A text whose tags the model lost: its runs are translated one by one."""
        segment = self._segments[number - 1]
        runs = single_runs(segment)
        got: dict[int, str] = {}
        for batch in batches({i: run.text for i, run in enumerate(runs, 1)}):
            got |= translation_answers(await self.ask(batch), dict(batch))
        if any(not got.get(i, "").strip() for i in range(1, len(runs) + 1)):
            return
        answer = joined(segment, [(run, got[i]) for i, run in enumerate(runs, 1)])
        value = translated(segment, answer)
        if value is not None:
            self._answers[number] = value

    def result(self, language: str, now: Any) -> StoredTranslation:
        if self.done != self.total:
            raise Untranslatable("translation_incomplete")
        heads = {
            segment.attr: str(self._answers[number])
            for number, segment in enumerate(self._segments[: self._heads], 1)
        }
        body = rebuilt(
            self._body,
            [
                (segment, self._answers[number])
                for number, segment in enumerate(self._segments, 1)
                if number > self._heads
            ],
        )
        doc: Doc[Any] = Doc()
        write_fragment(doc.get(CONTENT, type=XmlFragment), body)
        return StoredTranslation(
            language,
            " ".join(heads.get("title", self.source.title).split()),
            heads.get("description", self.source.description),
            doc.get_update(),
            now,
        )


def _escaped(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def encoded(content: bytes) -> str:
    return base64.b64encode(content).decode()


async def forget_expired(services: Services) -> int:
    """Deletes the translations of the pages changed since."""
    store = TranslationStore(services.engine)
    after: UUID | None = None
    removed = 0
    while pages := await store.pages(after, 100):
        after = pages[-1]
        for page_id in pages:
            page = await services.documents.get_page(page_id)
            if page is None:
                continue
            source = await source_of(services, page)
            removed += await store.forget_expired(page_id, source.digest)
            await asyncio.sleep(0)
    if removed:
        logger.info("expired translations removed: %d", removed)
    return removed


@dataclass(eq=False)
class TranslationCleaner:
    services: Services
    _periodic: PeriodicTask = field(init=False)

    def __post_init__(self) -> None:
        self._periodic = PeriodicTask(
            lambda: forget_expired(self.services),
            PERIOD,
            logger=logger,
            failure="clean-up of the expired translations failed",
            first_delay=FIRST_DELAY,
        )

    def start(self) -> None:
        self._periodic.start()

    async def stop(self) -> None:
        await self._periodic.stop()
