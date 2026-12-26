"""What the assistant is given beyond the current page (ADR 0033):

- the **passages** of the workspace closest to a question, from the index by meaning, in
  the workspaces the person can read;
- the **template** a location gives to its new pages (ADR 0026), as Markdown, so that what
  the assistant writes there follows it.

The embedding of a question is a request of the person on the embedding key: it counts
against their quota of that key. When it cannot be made (quota used up, provider error),
only the full-text half of the ranking is used.
"""

import logging
import time
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pycrdt import XmlFragment

from trameo.ai import (
    AiSettings,
    BlockedAddress,
    ContextPassage,
    ContextTemplate,
    KeyInfo,
    ProviderError,
    Unreadable,
)
from trameo.api.bootstrap import Services
from trameo.blocks import Node, expand_synced, fragment_to_json
from trameo.core.i18n import tr
from trameo.core.network import local_url
from trameo.documents import CONTENT
from trameo.documents.automation_ops import TEMPLATE_PARENT, expand_template
from trameo.documents.models import Page
from trameo.documents.properties import root_entry
from trameo.identity import SessionUser
from trameo.search.semantic import Passage, model_tag, page_label
from trameo.workspaces import root_doc_id

logger = logging.getLogger(__name__)

MAX_QUERY_CHARS = 8000
CACHE_SECONDS = 300.0
CACHE_SIZE = 256
TEMPLATE_DEPTH = 8

# (model, text) → (expiry, vector): the same query does not cost twice.
_vectors: OrderedDict[tuple[str, str], tuple[float, list[float]]] = OrderedDict()


@dataclass(frozen=True, slots=True)
class Query:
    """A question ready to be searched: the model of the index, and the question's vector
    (None: full-text only)."""

    model: str
    vector: list[float] | None
    text: str


# --- AI access per folder or page (#112) ------------------------------------------------


def levels_for(local: bool) -> tuple[str, ...]:
    """The AI levels of the pages a model may read: a local model also those restricted to
    local models."""
    return ("all", "local") if local else ("all",)


def allowed(page: Page, local: bool) -> bool:
    """Whether a model may read this page (with its local model or not)."""
    return page.ai_access in levels_for(local)


async def key_is_local(key: KeyInfo) -> bool:
    """A key whose address stays on the local network: its model is local."""
    return await local_url(key.base_url)


def _cached(key: tuple[str, str]) -> list[float] | None:
    found = _vectors.get(key)
    if found is None:
        return None
    if found[0] < time.monotonic():
        del _vectors[key]
        return None
    _vectors.move_to_end(key)
    return found[1]


def _remember(key: tuple[str, str], vector: list[float]) -> None:
    _vectors[key] = (time.monotonic() + CACHE_SECONDS, vector)
    while len(_vectors) > CACHE_SIZE:
        _vectors.popitem(last=False)


async def semantic_on(services: Services, settings: AiSettings) -> bool:
    return await services.ai.embedding_key(settings) is not None


async def question(
    services: Services,
    user: SessionUser,
    workspace_id: UUID | None,
    text: str,
    settings: AiSettings,
    local: bool = False,
) -> Query | None:
    """The question embedded with the model of the index; None when there is no index.

    On a page limited to local models (#736), the question is embedded only when the index's
    embedding model is local too: it would otherwise be sent to an online provider.
    """
    chosen = await services.ai.embedding_key(settings)
    if chosen is None:
        return None
    key, model = chosen
    if local and not await key_is_local(key):
        return None
    tag = model_tag(key.id, model.id)
    text = " ".join(text.split())[:MAX_QUERY_CHARS]
    cached = _cached((tag, text))
    if cached is not None or not text:
        return Query(tag, cached, text)
    states = await services.ai.quota_states(user.user.id, [key])
    state = states.get(key.id)
    if state is not None and state.exhausted:
        return Query(tag, None, text)
    try:
        embedded = await services.ai.embed(key, model.id, [text], settings, "query", local=local)
    except (ProviderError, BlockedAddress, Unreadable) as exc:
        logger.info("semantic search: question not embedded (%s)", getattr(exc, "reason", exc))
        return Query(tag, None, text)
    if embedded.usage.input_tokens or embedded.usage.output_tokens:
        await services.ai.record_usage(
            user_id=user.user.id,
            workspace_id=workspace_id,
            key=key,
            model=model.id,
            feature="embed",
            input_tokens=embedded.usage.input_tokens,
            output_tokens=embedded.usage.output_tokens,
            estimated=embedded.usage.estimated,
        )
    vector = embedded.vectors[0]
    _remember((tag, text), vector)
    return Query(tag, vector, text)


async def chat_passages(
    services: Services,
    query: Query,
    workspace_id: UUID,
    exclude: Iterable[UUID],
    budget_chars: int,
    local: bool = False,
) -> list[ContextPassage]:
    """The passages of the workspace closest to the question, outside the pages already
    sent and those the model may not read, best first, while they fit."""
    found = await services.semantic.passages(
        model=query.model,
        vector=query.vector,
        query=query.text,
        workspaces=[workspace_id],
        exclude=exclude,
        limit=16,
        levels=levels_for(local),
    )
    kept: list[ContextPassage] = []
    for passage in found:
        size = len(passage.content) + len(passage.title) + 40
        if size > budget_chars:
            continue
        kept.append(
            ContextPassage(
                passage.page_id,
                page_label(passage.title.strip() or tr("Untitled"), passage.path),
                passage.content,
            )
        )
        budget_chars -= size
    return kept


async def page_hits(
    services: Services, query: Query, workspaces: Iterable[UUID], limit: int
) -> list[Passage]:
    """Pages found by meaning, each with its best passage, best first."""
    found = await services.semantic.passages(
        model=query.model,
        vector=query.vector,
        query=query.text,
        workspaces=workspaces,
        limit=limit * 4,
    )
    seen: set[UUID] = set()
    hits: list[Passage] = []
    for passage in found:
        if passage.page_id in seen:
            continue
        seen.add(passage.page_id)
        hits.append(passage)
        if len(hits) >= limit:
            break
    return hits


# --- Templates of a location ----------------------------------------------------------------


async def location_template(
    services: Services, workspace_id: UUID, location_id: UUID | None, local: bool = False
) -> ContextTemplate | None:
    """The template a folder or a database gives to its new pages or rows, its `{{PARENT}}`
    chain expanded (ADR 0026); None when the location has none, or it is trashed. A
    template the model may not read (#112) is left out."""
    if location_id is None:
        return None
    root = await services.load_doc(root_doc_id(workspace_id))
    location = root_entry(root, location_id)
    template_id = location.get("defaultTemplate") if location is not None else None
    if not isinstance(template_id, str):
        return None

    async def usable(item_id: str) -> Page | None:
        try:
            page = await services.documents.get_page(UUID(item_id))
        except ValueError:
            return None
        entry = root_entry(root, UUID(item_id))
        if page is None or page.in_trash or page.workspace_id != workspace_id:
            return None
        if not allowed(page, local):
            return None
        if entry is None or entry.get("template") is not True:
            return None
        return page

    template = await usable(template_id)
    if template is None:
        return None
    loader = services.synced_loader(workspace_id)

    # Each template of the chain is read once, whatever the number of its `{{PARENT}}` lines.
    contents: dict[UUID, dict[str, Any]] = {}
    parents: dict[UUID, UUID | None] = {}
    current: UUID | None = template.id
    while current is not None and current not in contents and len(contents) <= TEMPLATE_DEPTH:
        if current != template.id and await usable(str(current)) is None:
            break
        doc = await services.load_doc(str(current))
        content: Node = fragment_to_json(doc.get(CONTENT, type=XmlFragment))
        contents[current] = dict(await expand_synced(content, loader))
        entry = root_entry(root, current)
        parent = entry.get(TEMPLATE_PARENT) if entry is not None else None
        try:
            parents[current] = UUID(parent) if isinstance(parent, str) else None
        except ValueError:
            parents[current] = None
        current = parents[current]
    nodes = expand_template(template.id, contents.get, lambda i: parents.get(i))
    every = await services.documents.list_pages(workspace_id)
    titles: dict[str, Any] = {**shown_titles(every, local)}
    markdown = services.blocks.to_markdown({"type": "doc", "content": nodes}, titles.get)
    location_page = await services.documents.get_page(location_id)
    return ContextTemplate(
        id=template.id,
        title=template.title.strip() or tr("Untitled"),
        markdown=markdown.strip(),
        location=(location_page.title.strip() if location_page else "") or tr("Untitled"),
    )


def shown_titles(pages: Iterable[Page], local: bool) -> dict[str, str]:
    """The current titles of the pages the model may read (#112): a link to another one
    keeps the title stored when it was inserted."""
    return {str(p.id): p.title.strip() or tr("Untitled") for p in pages if allowed(p, local)}


def chat_location(page: Page | None) -> UUID | None:
    """Where a page drafted from the chat would go: in the current page when it is a folder
    or a database, else next to it."""
    if page is None:
        return None
    return page.id if page.kind in ("folder", "database") else page.parent_id


# The guidelines given to the assistant (#499), at most.
MAX_GUIDELINES = 8_000


async def guidelines(services: Services, workspace_id: UUID, local: bool = False) -> str | None:
    """The workspace's AI guidelines page, as Markdown, cut to `MAX_GUIDELINES`; None when
    the model may not read it (#112)."""
    page_id = (await services.ai.guidelines_pages([workspace_id])).get(workspace_id)
    page = await services.documents.get_page(page_id) if page_id is not None else None
    if page is None or page.in_trash or page.workspace_id != workspace_id or page.kind != "page":
        return None
    if not allowed(page, local):
        return None
    every = await services.documents.list_pages(workspace_id)
    titles = shown_titles(every, local)
    doc = await services.load_doc(str(page.id))
    content: Node = fragment_to_json(doc.get(CONTENT, type=XmlFragment))
    content = await services.page_expander(workspace_id, levels_for(local))(content, page.id)
    text = services.blocks.to_markdown(content, titles.get, lambda _other: None).strip()
    return text[:MAX_GUIDELINES] or None
