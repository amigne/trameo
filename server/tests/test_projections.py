"""Background projections of the Yjs documents: a change that comes in while the previous
one is being written is not lost (#282)."""

import asyncio
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from pycrdt import Doc

from trameo.documents.service import TreeProjector
from trameo.search.indexer import SearchIndexer


class _Gate:
    """Records the calls; the first one waits until it is let through."""

    def __init__(self) -> None:
        self.calls: list[Any] = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self, value: Any) -> None:
        self.calls.append(value)
        if len(self.calls) == 1:
            self.entered.set()
            await self.release.wait()


async def test_tree_change_during_a_projection_is_projected() -> None:
    gate = _Gate()

    async def replace_tree(workspace_id: Any, nodes: Any, tags: Any) -> None:
        await gate(nodes)

    projector = TreeProjector(SimpleNamespace(replace_tree=replace_tree), delay=0)  # type: ignore[arg-type]
    workspace = uuid4()
    projector.notify(workspace, Doc())
    await asyncio.wait_for(gate.entered.wait(), 5)
    # The icon removed (#282) while the previous projection is written.
    projector.notify(workspace, Doc())
    gate.release.set()
    await asyncio.wait_for(projector.flush(), 5)
    assert len(gate.calls) == 2


async def test_root_change_during_its_indexing_is_indexed() -> None:
    gate = _Gate()
    first, second = Doc(), Doc()

    async def nobody(workspace_id: Any) -> dict[str, str]:
        return {}

    async def refresh_orphans(workspace_id: Any) -> None:
        return None

    async def write_props(workspace_id: Any, values: Any) -> None:
        await gate(values)

    indexer = SearchIndexer(
        service=SimpleNamespace(write_props=write_props, refresh_orphans=refresh_orphans),  # type: ignore[arg-type]
        texts=SimpleNamespace(root_props=lambda doc, people: doc),  # type: ignore[arg-type]
        people=nobody,
        workspace_of=nobody,  # type: ignore[arg-type]
        load=nobody,  # type: ignore[arg-type]
        delay=0,
    )
    workspace = uuid4()
    indexer.notify_root(workspace, first)
    await asyncio.wait_for(gate.entered.wait(), 5)
    indexer.notify_root(workspace, second)
    gate.release.set()
    await asyncio.wait_for(indexer.flush(), 5)
    assert gate.calls == [first, second]
