"""Merging two pages (#114): the content of one is added at the end of the other, the
links to it (content, relations, subpages) lead to the kept page, and it goes to the
trash, where it can be restored.

The documents are changed through the hub, like any change from the server, so open
pages follow at once."""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from pycrdt import Doc, Map, XmlFragment

from trameo.documents.tree import AI_ACCESS, CONTENT, PAGES, ai_levels, effective_parents, read_tree
from trameo.sync.hub import DocumentRemoved
from trameo.transfer.workspace_archive import append_children, remap_in_place, remapped_update
from trameo.workspaces.service import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services


class MergeError(Exception):
    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


# Size of the two documents together, in bytes: a page merged again and again into another
# doubles each time.
MAX_MERGED: Final = 16 * 1024 * 1024
# Blocks of one page times those of the other.
MAX_MERGED_BLOCKS: Final = 10_000_000


def _document(state: bytes) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    doc.apply_update(state)
    return doc


async def _copy_of(services: Services, doc_id: str) -> Doc[Any]:
    return await asyncio.to_thread(_document, (await services.load_doc(doc_id)).get_update())


def merged_update(kept: bytes, other: bytes, ids: dict[str, str]) -> bytes:
    """What adds the content of `other` at the end of `kept`, both given as updates; the
    links of `ids` in it are rewritten."""
    if len(other) + len(kept) > MAX_MERGED:
        raise MergeError("The merged page would be too long", "merge_too_long")
    source: Doc[Any] = Doc()
    source.apply_update(other)
    target: Doc[Any] = Doc()
    target.apply_update(kept)
    before = target.get_state()
    content, moved = target.get(CONTENT, type=XmlFragment), source.get(CONTENT, type=XmlFragment)
    # Each block added goes past those already there.
    if len(content.children) * len(moved.children) > MAX_MERGED_BLOCKS:
        raise MergeError("The merged page would be too long", "merge_too_long")
    with target.transaction():
        append_children(content, moved)
        # Links of the moved content to the merged page now lead to the kept one.
        remap_in_place(content, ids)
    return target.get_update(before)


def _merged_tree(root: Doc[Any], kept_id: UUID, other_id: UUID, ids: dict[str, str]) -> bytes:
    """What the merge changes in the tree. The kept page takes the AI access of the merged
    one when it is more restricted (#735)."""
    entries = root.get(PAGES, type=Map)
    nodes = read_tree(root)
    parents = effective_parents(nodes)
    levels = ai_levels(nodes, parents)
    # The kept page may be under the merged one: it takes its place in the tree, since it
    # would otherwise end up under itself.
    above = parents.get(kept_id)
    while above is not None and above != other_id:
        above = parents[above]
    strictness = {"all": 0, "local": 1, "off": 2}
    stricter = levels.get(other_id, "all")
    before = root.get_state()
    with root.transaction(origin="merge"):
        kept_entry = entries.get(str(kept_id))
        if isinstance(kept_entry, Map) and strictness.get(stricter, 0) > strictness.get(
            levels.get(kept_id, "all"), 0
        ):
            kept_entry[AI_ACCESS] = stricter
        if isinstance(kept_entry, Map) and above == other_id:
            place = parents[other_id]
            kept_entry["parent"] = str(place) if place is not None else None
            # What it had from the pages it leaves, it keeps as its own.
            had = max(stricter, levels.get(kept_id, "all"), key=lambda v: strictness.get(v, 0))
            there = levels.get(place, "all") if place is not None else "all"
            if strictness.get(had, 0) > strictness.get(there, 0):
                kept_entry[AI_ACCESS] = had
        for key, entry in list(entries.items()):
            if key != str(other_id) and isinstance(entry, Map):
                remap_in_place(entry, ids)
        merged = entries.get(str(other_id))
        if isinstance(merged, Map):
            merged["trashedAt"] = float(time.time() * 1000)
            if "eraseAt" in merged:
                del merged["eraseAt"]
    return root.get_update(before)


async def merge_pages(
    services: Services, user: Any, workspace_id: UUID, kept_id: UUID, other_id: UUID
) -> None:
    """Merges `other_id` into `kept_id`, two pages of the workspace outside the trash."""
    if kept_id == other_id:
        raise MergeError("Choose two different pages", "merge_same_page")
    pages = {p.id: p for p in await services.documents.list_pages(workspace_id)}
    for page_id in (kept_id, other_id):
        page = pages.get(page_id)
        if page is None or page.kind != "page" or page.in_trash:
            raise MergeError(
                "Only pages of this workspace outside the trash merge", "merge_not_a_page"
            )
    # The workspace home and the AI guidelines page are set by an owner (#99), so a merge —
    # a write-level action — must not move those roles by sending such a page to the trash
    # (#720). Merging another page into one of them is fine: the role stays where it is.
    workspace = await services.workspaces.get(workspace_id)
    guidelines = await services.ai.guidelines_pages([workspace_id])
    special = {
        workspace.home_page_id if workspace is not None else None,
        guidelines.get(workspace_id),
    }
    if other_id in special:
        raise MergeError(
            "The workspace home or guidelines page cannot be merged into another",
            "merge_special_page",
        )
    root_id = root_doc_id(workspace_id)
    root = await _copy_of(services, root_id)
    entries = root.get(PAGES, type=Map)
    for page_id in (kept_id, other_id):
        entry = entries.get(str(page_id))
        if isinstance(entry, Map) and entry.get("locked") is True:
            raise MergeError("A locked page cannot be merged", "merge_locked")
    ids = {str(other_id): str(kept_id)}

    # The content, at the end of the kept page.
    other = (await services.load_doc(str(other_id))).get_update()
    kept = (await services.load_doc(str(kept_id))).get_update()
    # Away from the loop: long pages take seconds.
    added = await asyncio.to_thread(merged_update, kept, other, ids)
    await services.hub.apply_server_update(str(kept_id), added, user)

    # Links to it from the other documents: pages, databases, synced contents.
    others = [str(p) for p in pages if p not in (kept_id, other_id)]
    for doc_id in sorted(await services.store.mentioning(others, [str(other_id)])):
        stored = (await services.load_doc(doc_id)).get_update()
        update = await asyncio.to_thread(remapped_update, stored, ids)
        if update is not None:
            # One of them moved away meanwhile: the others still follow.
            with contextlib.suppress(DocumentRemoved):
                await services.hub.apply_server_update(doc_id, update, user)

    # The tree: relations and subpages follow; the merged page goes to the trash.
    update = await asyncio.to_thread(_merged_tree, root, kept_id, other_id, ids)
    if update:
        await services.hub.apply_server_update(root_id, update, user)
    await services.projector.flush()
