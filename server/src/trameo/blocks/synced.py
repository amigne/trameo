"""Synced blocks (ADR 0028): the same content shown in several places.

A `syncedBlock` node only names its content (`syncId`), which lives in a document of its
own. Before converting a page (Markdown export, search), its synced blocks are *expanded*:
each one receives the content of its document as children, so that the converters render
it at every place it is shown. Mirror of `packages/editor/src/synced.ts`.
"""

from collections.abc import Awaitable, Callable
from typing import Any, Final
from uuid import UUID

from trameo.blocks.content import Node

SYNCED_BLOCK: Final = "syncedBlock"
SYNC_ATTR: Final = "syncId"
# Synced blocks inside synced blocks: deeper levels are left empty.
MAX_DEPTH: Final = 8

# Content of a synced block: its document as ProseMirror JSON, None if it cannot be read
# (unknown id, another workspace).
LoadSynced = Callable[[UUID], Awaitable[Node | None]]


def sync_id(attrs: dict[str, Any] | None) -> UUID | None:
    value = (attrs or {}).get(SYNC_ATTR)
    if not isinstance(value, str):
        return None
    try:
        parsed = UUID(value)
    except ValueError:
        return None
    return parsed if str(parsed) == value else None


def collect_synced_ids(node: Node) -> list[UUID]:
    """Ids of the synced blocks shown by a node, in reading order, without duplicates.
    The content of the synced blocks themselves is not looked into."""
    found: list[UUID] = []
    stack = [node]
    while stack:
        current = stack.pop()
        if current.get("type") == SYNCED_BLOCK:
            found_id = sync_id(current.get("attrs"))
            if found_id is not None and found_id not in found:
                found.append(found_id)
            continue
        stack.extend(reversed(current.get("content") or []))
    return found


async def expand_synced(node: Node, load: LoadSynced) -> Node:
    """A copy of `node` whose synced blocks hold their content as children.

    A synced block shown inside itself (directly or not) is left empty, and so is one
    whose content cannot be loaded. Each document is loaded once.
    """
    cache: dict[UUID, Node | None] = {}

    async def content_of(found_id: UUID) -> Node | None:
        if found_id not in cache:
            cache[found_id] = await load(found_id)
        return cache[found_id]

    async def walk(current: Node, inside: tuple[UUID, ...]) -> Node:
        if current.get("type") == SYNCED_BLOCK:
            found_id = sync_id(current.get("attrs"))
            out = {k: v for k, v in current.items() if k != "content"}
            if found_id is None or found_id in inside or len(inside) >= MAX_DEPTH:
                return out
            doc = await content_of(found_id)
            if doc is None:
                return out
            children = [
                await walk(child, (*inside, found_id)) for child in doc.get("content") or []
            ]
            if children:
                out["content"] = children
            return out
        children_in = current.get("content")
        if not children_in:
            return current
        return {**current, "content": [await walk(child, inside) for child in children_in]}

    return await walk(node, ())
