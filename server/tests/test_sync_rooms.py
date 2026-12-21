"""Rooms of the sync hub (#548): one room per document while anyone uses it, freed once
nobody does."""

import asyncio
from typing import Any

import pytest
from pycrdt import Doc, Text

from trameo.sync import ProtocolError
from trameo.sync.hub import SyncHub
from trameo.sync.protocol import SyncFrame, SyncStep
from trameo.sync.store import LoadedDoc


class Peer:
    def __init__(self, principal: str = "alice") -> None:
        self.principal = principal
        self.received: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.received.append(data)

    def close(self) -> None:
        pass


class Store:
    """The updates of each document in memory. `gate` holds loads, `slow` holds appends."""

    def __init__(self) -> None:
        self.updates: dict[str, list[bytes]] = {}
        self.loads = 0
        self.gate: asyncio.Event | None = None
        self.slow: dict[bytes, asyncio.Event] = {}

    async def load(self, doc_id: str) -> LoadedDoc:
        self.loads += 1
        if self.gate is not None:
            await self.gate.wait()
        doc: Doc[Any] = Doc()
        for update in self.updates.get(doc_id, []):
            doc.apply_update(update)
        return LoadedDoc(doc, len(self.updates.get(doc_id, [])), 0)

    async def append(self, doc_id: str, payload: bytes, *args: Any) -> int:
        if payload in self.slow:
            await self.slow[payload].wait()
        self.updates.setdefault(doc_id, []).append(payload)
        return len(self.updates[doc_id])

    async def snapshot(self, *args: Any) -> None:
        pass


class Authorizer:
    def __init__(self) -> None:
        self.decision = "allow"
        self.held: asyncio.Event | None = None

    async def __call__(self, principal: object, doc_id: str, action: str) -> str:
        if self.held is not None:
            await self.held.wait()
        return self.decision


def _hub() -> tuple[SyncHub, Store, Authorizer]:
    store, authorize = Store(), Authorizer()
    hub = SyncHub(store=store, authorize=authorize)  # type: ignore[arg-type]
    return hub, store, authorize


def _update(text: str) -> bytes:
    doc: Doc[Any] = Doc()
    doc.get("content", type=Text).insert(0, text)
    return doc.get_update()


def _text(doc: Doc[Any]) -> str:
    return str(doc.get("content", type=Text))


async def _settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


async def test_concurrent_server_writes_keep_one_room() -> None:
    """Two server writes, a client subscribing while the second is being stored: the room
    it joins has both updates, and stays the only one."""
    hub, store, _ = _hub()
    first, second = _update("a"), _update("b")
    held = asyncio.Event()
    store.slow[second] = held
    # The second is stored first and holds the room while the first waits for it.
    writing = asyncio.create_task(hub.apply_server_update("page", second))
    await _settle()
    waiting = asyncio.create_task(hub.apply_server_update("page", first))
    peer = Peer()
    hub.connect(peer)
    joining = asyncio.create_task(hub.handle(peer, SyncFrame("page", SyncStep.STEP1, b"\x00")))
    await _settle()
    assert list(hub._rooms) == ["page"]
    held.set()
    await asyncio.gather(writing, waiting, joining)
    assert store.loads == 1
    assert list(hub._rooms) == ["page"]
    room = hub._rooms["page"]
    assert peer in room.peers
    assert sorted(_text(room.doc)) == ["a", "b"]
    await hub.disconnect(peer)
    assert hub._rooms == {}


async def test_retry_does_not_join_a_peer_gone_meanwhile() -> None:
    hub, _, authorize = _hub()
    peer = Peer()
    hub.connect(peer)
    authorize.decision = "pending"
    await hub.handle(peer, SyncFrame("page", SyncStep.STEP1, b"\x00"))
    authorize.decision = "allow"
    authorize.held = asyncio.Event()
    retrying = asyncio.create_task(hub.retry_pending())
    await _settle()
    await hub.disconnect(peer)
    authorize.held.set()
    await retrying
    assert hub._rooms == {}


async def test_invalid_state_vector_leaves_no_room() -> None:
    hub, _, _ = _hub()
    peer = Peer()
    hub.connect(peer)
    with pytest.raises(ProtocolError):
        await hub.handle(peer, SyncFrame("page", SyncStep.STEP1, b"\xff\xff\xff"))
    assert hub._rooms == {}


async def test_one_waiter_cancelled_does_not_cancel_the_load() -> None:
    hub, store, _ = _hub()
    store.gate = asyncio.Event()
    first, second = Peer(), Peer()
    hub.connect(first)
    hub.connect(second)
    cancelled = asyncio.create_task(hub.handle(first, SyncFrame("page", SyncStep.STEP1, b"\x00")))
    waiting = asyncio.create_task(hub.handle(second, SyncFrame("page", SyncStep.STEP1, b"\x00")))
    await _settle()
    cancelled.cancel()
    await _settle()
    store.gate.set()
    await waiting
    assert cancelled.cancelled()
    assert store.loads == 1
    assert second in hub._rooms["page"].peers
    await hub.disconnect(second)
    assert hub._rooms == {}


async def test_load_with_every_waiter_cancelled_is_freed() -> None:
    hub, store, _ = _hub()
    store.gate = asyncio.Event()
    writing = asyncio.create_task(hub.apply_server_update("page", _update("a")))
    await _settle()
    writing.cancel()
    await _settle()
    store.gate.set()
    await _settle()
    assert hub._rooms == {}
    assert not hub._loading
