"""Keeping the index by meaning up to date (ADR 0033), in the `worker`.

Every minute: the pages whose text (from the search index) or model changed since they were
embedded are cut into chunks and embedded with the key and model chosen by the
administrator, a batch at a time, for at most `budget` seconds. Rows of another model and
of pages that must no longer be indexed are removed first.
"""

import logging
import time
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.ai import AiService, BlockedAddress, ProviderError, Unreadable
from trameo.search.semantic import SemanticIndex, chunk_text, embedding_input, model_tag

logger = logging.getLogger(__name__)

PAGES_PER_BATCH = 16
TEXTS_PER_CALL = 32


@dataclass(slots=True)
class IndexReport:
    pages: int = 0
    chunks: int = 0
    tokens: int = 0
    removed: int = 0
    error: str | None = None


async def run_semantic_index(
    engine: AsyncEngine, ai: AiService, budget: float = 20.0
) -> IndexReport:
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
    report.removed = await index.cleanup(tag, excluded)
    deadline = time.monotonic() + budget
    while time.monotonic() < deadline:
        pending = await index.pending(tag, excluded, PAGES_PER_BATCH)
        if not pending:
            break
        chunks = {page.page_id: chunk_text(page.text) for page in pending}
        inputs = [
            embedding_input(page.title, chunk) for page in pending for chunk in chunks[page.page_id]
        ]
        vectors: list[list[float]] = []
        try:
            for start in range(0, len(inputs), TEXTS_PER_CALL):
                part = inputs[start : start + TEXTS_PER_CALL]
                embedded = await ai.embed(key, model.id, part, settings)
                vectors += embedded.vectors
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
        except (ProviderError, BlockedAddress, Unreadable) as exc:
            report.error = getattr(exc, "reason", type(exc).__name__)
            logger.warning("semantic index: embedding failed (%s)", report.error)
            break
        position = 0
        for page in pending:
            parts = chunks[page.page_id]
            await index.write(
                page.page_id,
                tag,
                page.source_hash,
                list(zip(parts, vectors[position : position + len(parts)], strict=True)),
            )
            position += len(parts)
            report.pages += 1
            report.chunks += len(parts)
    return report
