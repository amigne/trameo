"""Keeping the index by meaning up to date (ADR 0033), in the `worker`.

Every minute: the pages whose text (from the search index) or model changed since they were
embedded are cut into chunks and embedded with the key and model chosen by the
administrator, a batch at a time, for at most `budget` seconds. Rows of another model and
of pages that must no longer be indexed are removed first.
"""

import logging
import time
from array import array
from collections import OrderedDict
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.ai import AiService, AiSettings, BlockedAddress, KeyInfo, ProviderError, Unreadable
from trameo.core.network import local_url
from trameo.search.semantic import (
    PendingPage,
    SemanticIndex,
    chunk_text,
    embedding_input,
    model_tag,
)

logger = logging.getLogger(__name__)

PAGES_PER_BATCH = 16
# `ProviderError.reason` of a call whose texts, or settings, are not accepted.
REFUSED = "request_refused"
TEXTS_PER_CALL = 32

# Texts sent per call, per model. A provider that refuses the first call of a run for its
# rate limit (often tokens per minute, on a free account) gets smaller calls from the next
# run on; a run without refusal lets them grow back. The worker is a long-lived process.
_call_size: dict[str, int] = {}


def call_size(tag: str) -> int:
    return _call_size.get(tag, TEXTS_PER_CALL)


def _shrink(tag: str) -> None:
    _call_size[tag] = max(1, call_size(tag) // 2)


def _grow(tag: str) -> None:
    _call_size[tag] = min(TEXTS_PER_CALL, call_size(tag) * 2)


@dataclass(slots=True)
class IndexReport:
    pages: int = 0
    chunks: int = 0
    tokens: int = 0
    removed: int = 0
    error: str | None = None


# Vectors received for pages not stored yet, per model and text. A page longer than what a
# provider accepts in a minute is embedded over several runs: what was received is never
# asked (nor paid) again. Kept small, as float32 arrays.
CACHE_SIZE = 512
_received: OrderedDict[tuple[str, str], array[float]] = OrderedDict()


def _remember(tag: str, text: str, vector: list[float]) -> None:
    _received[(tag, text)] = array("f", vector)
    _received.move_to_end((tag, text))
    while len(_received) > CACHE_SIZE:
        _received.popitem(last=False)


def _recall(tag: str, text: str) -> list[float] | None:
    found = _received.get((tag, text))
    return found.tolist() if found is not None else None


@dataclass(slots=True)
class _Batch:
    """Pages being embedded, their chunks, and the vectors received so far (in the order of
    the chunks; None until received)."""

    pages: list[PendingPage]
    chunks: dict[UUID, list[str]]
    vectors: list[list[float] | None] = field(default_factory=list)
    written: int = 0
    position: int = 0
    # Pages with a text the model does not take: stored without passages, so that they are
    # not asked again until they change.
    refused: set[UUID] = field(default_factory=set)

    async def store_done(self, index: SemanticIndex, tag: str, report: IndexReport) -> None:
        """Stores, in order, every page whose chunks all have their vector: a refusal later
        in the batch does not lose them."""
        while self.written < len(self.pages):
            page = self.pages[self.written]
            parts = self.chunks[page.page_id]
            end = self.position + len(parts)
            if page.page_id in self.refused:
                await index.write(page.page_id, tag, page.source_hash, [])
                self.position = end
                self.written += 1
                continue
            vectors = [v for v in self.vectors[self.position : end] if v is not None]
            if len(vectors) < len(parts):
                return
            await index.write(
                page.page_id, tag, page.source_hash, list(zip(parts, vectors, strict=True))
            )
            self.position = end
            self.written += 1
            report.pages += 1
            report.chunks += len(parts)


async def _accepts(
    ai: AiService, key: KeyInfo, model: str, settings: AiSettings, local: bool
) -> bool:
    """Whether the model embeds an ordinary text: if not, no page is to blame."""
    try:
        await ai.embed(key, model, ["Trameo"], settings, local=local)
    except ProviderError, BlockedAddress, Unreadable:
        return False
    return True


async def run_semantic_index(
    engine: AsyncEngine, ai: AiService, budget: float = 20.0, only: UUID | None = None
) -> IndexReport:
    """Embeds the pages whose text changed, within `budget` seconds; those of the workspace
    `only` if given (the tests, #561)."""
    report = IndexReport()
    settings = await ai.settings()
    index = SemanticIndex(engine)
    if not settings.embedding_key or not settings.embedding_model:
        await index.clear()
        return report
    chosen = await ai.embedding_key(settings)
    if chosen is None:
        # Off, or the key cannot be used (unreadable, removed model): the index is kept.
        return report
    key, model = chosen
    tag = model_tag(key.id, model.id)
    excluded = await ai.disabled_workspaces()
    # Pages restricted to local models (#112) are embedded only by a local model.
    local_ok = await local_url(key.base_url)
    report.removed = await index.cleanup(tag, excluded, local_ok)
    deadline = time.monotonic() + budget
    calls = 0
    while time.monotonic() < deadline and report.error is None:
        pending = await index.pending(tag, excluded, PAGES_PER_BATCH, only, local_ok)
        if not pending:
            break
        batch = _Batch(pending, {page.page_id: chunk_text(page.text) for page in pending})
        inputs = [
            embedding_input(page.title, chunk, page.path)
            for page in pending
            for chunk in batch.chunks[page.page_id]
        ]
        owners = [page for page in pending for _ in batch.chunks[page.page_id]]
        batch.vectors = [_recall(tag, text) for text in inputs]
        missing = [i for i, vector in enumerate(batch.vectors) if vector is None]
        await batch.store_done(index, tag, report)
        start = 0
        while start < len(missing):
            if time.monotonic() >= deadline:
                return report
            positions = missing[start : start + call_size(tag)]
            part = [inputs[i] for i in positions]
            try:
                embedded = await ai.embed(key, model.id, part, settings, local=local_ok)
            except (ProviderError, BlockedAddress, Unreadable) as exc:
                if isinstance(exc, ProviderError) and exc.reason == REFUSED:
                    # A text the model does not take: the others go on without it.
                    if len(part) > 1:
                        _call_size[tag] = max(1, len(part) // 2)
                        continue
                    if calls or await _accepts(ai, key, model.id, settings, local_ok):
                        calls += 1
                        refused = owners[positions[0]].page_id
                        batch.refused.add(refused)
                        logger.warning("semantic index: page %s refused", refused)
                        missing = [i for i in missing[start:] if owners[i].page_id != refused]
                        start = 0
                        await batch.store_done(index, tag, report)
                        continue
                report.error = getattr(exc, "reason", type(exc).__name__)
                if report.error == "rate_limited" and calls == 0:
                    _shrink(tag)
                logger.warning(
                    "semantic index: embedding failed (%s), %d texts per call",
                    report.error,
                    call_size(tag),
                )
                break
            calls += 1
            start += len(part)
            for i, vector in zip(positions, embedded.vectors, strict=True):
                batch.vectors[i] = vector
                _remember(tag, inputs[i], vector)
            tokens = embedded.usage.input_tokens + embedded.usage.output_tokens
            report.tokens += tokens
            if tokens:
                await ai.record_usage(
                    user_id=None,
                    workspace_id=None,
                    key=key,
                    model=model.id,
                    feature="embed",
                    input_tokens=embedded.usage.input_tokens,
                    output_tokens=embedded.usage.output_tokens,
                    estimated=embedded.usage.estimated,
                )
            await batch.store_done(index, tag, report)
    if report.error is None and calls:
        _grow(tag)
    return report
