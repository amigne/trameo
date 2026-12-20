"""Pending subscriptions and connections per account (#463), on the hub alone."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from pycrdt import Doc, Text

from trameo.sync import ProtocolError
from trameo.sync.hub import MAX_PENDING_PER_ACCOUNT, Room, SyncHub
from trameo.sync.protocol import SyncFrame, SyncStep

ALICE, MALLORY = UUID(int=1), UUID(int=2)


class Peer:
    def __init__(self, principal: str) -> None:
        self.principal = principal
        self.received: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.received.append(data)

    def close(self) -> None:
        pass


class Store:
    """Only what applying an update needs."""

    def __init__(self) -> None:
        self.appended = 0

    async def append(self, *args: Any) -> int:
        self.appended += 1
        return self.appended

    async def snapshot(self, *args: Any) -> None:
        pass


class Authorizer:
    """Allows the page "page"; any other document is pending. Counts the decisions."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, principal: object, doc_id: str, action: str) -> str:
        self.calls += 1
        await asyncio.sleep(0)
        return "allow" if doc_id == "page" else "pending"


def _hub() -> tuple[SyncHub, Authorizer, Store]:
    authorize, store = Authorizer(), Store()
    hub = SyncHub(
        store=store,  # type: ignore[arg-type]
        authorize=authorize,  # type: ignore[arg-type]
        author_of=lambda principal: {"alice": ALICE, "mallory": MALLORY}.get(str(principal)),
    )
    return hub, authorize, store


def _edit(doc: Doc[Any], text: str) -> bytes:
    before = doc.get_state()
    doc.get("content", type=Text).insert(0, text)
    return doc.get_update(before)


async def _subscribe_pending(hub: SyncHub, peer: Peer, count: int) -> None:
    for _ in range(count):
        await hub.handle(peer, SyncFrame(str(uuid4()), SyncStep.STEP1, b"\x00"))


async def test_pending_subscriptions_cost_nothing_to_a_writer() -> None:
    hub, authorize, store = _hub()
    writer = Peer("alice")
    hub.connect(writer)
    hub._rooms["page"] = Room("page", Doc(), 0, 0, peers={writer})
    attackers = [Peer("mallory") for _ in range(4)]
    for peer in attackers:
        hub.connect(peer)
    await _subscribe_pending(hub, attackers[0], MAX_PENDING_PER_ACCOUNT - 1)
    before = authorize.calls
    doc: Doc[Any] = Doc()
    for i in range(10):
        await hub.handle(writer, SyncFrame("page", SyncStep.UPDATE, _edit(doc, str(i))))
    # One decision per update: the writer's own.
    assert authorize.calls - before == 10
    assert store.appended == 10


async def test_pending_subscriptions_are_capped_per_account() -> None:
    hub, _, _ = _hub()
    first, second, other = Peer("mallory"), Peer("mallory"), Peer("alice")
    for peer in (first, second, other):
        hub.connect(peer)
    await _subscribe_pending(hub, first, MAX_PENDING_PER_ACCOUNT // 2)
    await _subscribe_pending(hub, second, MAX_PENDING_PER_ACCOUNT // 2)
    # The account's other connections count too.
    with pytest.raises(ProtocolError):
        await _subscribe_pending(hub, second, 1)
    # Another account is not held back.
    await _subscribe_pending(hub, other, 1)


async def test_retries_asked_while_one_runs_make_one_more_pass() -> None:
    hub, authorize, _ = _hub()
    peer = Peer("alice")
    hub.connect(peer)
    await _subscribe_pending(hub, peer, 3)
    before = authorize.calls
    await asyncio.gather(*(hub.retry_pending() for _ in range(10)))
    # Ten asked at once: the running pass and one more, three decisions each.
    assert authorize.calls - before == 6
