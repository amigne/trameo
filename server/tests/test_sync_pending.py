"""Pending subscriptions and connections per account (#463), on the hub alone."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from pycrdt import Doc, Text

from trameo.sync import ProtocolError
from trameo.sync import hub as hub_module
from trameo.sync.hub import MAX_PENDING_PER_ACCOUNT, Room, SyncHub
from trameo.sync.protocol import SyncFrame, SyncStep, encode_denied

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
    """Allows the page "page" and the documents of `allowed`; fails on those of `failing`;
    any other document is pending. Counts the decisions."""

    def __init__(self) -> None:
        self.calls = 0
        self.allowed: set[str] = set()
        self.failing: set[str] = set()

    async def __call__(self, principal: object, doc_id: str, action: str) -> str:
        self.calls += 1
        await asyncio.sleep(0)
        if doc_id in self.failing:
            raise RuntimeError("database gone")
        return "allow" if doc_id == "page" or doc_id in self.allowed else "pending"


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


def _denied(peer: Peer, doc_id: str) -> bool:
    return encode_denied(doc_id, "read") in peer.received


async def test_pending_subscriptions_expire(monkeypatch: pytest.MonkeyPatch) -> None:
    hub, _, _ = _hub()
    peer = Peer("alice")
    hub.connect(peer)
    clock = [1000.0]
    monkeypatch.setattr(hub_module.time, "monotonic", lambda: clock[0])
    await hub.handle(peer, SyncFrame("old", SyncStep.STEP1, b"\x00"))
    clock[0] += hub_module.PENDING_TTL / 2
    await hub.handle(peer, SyncFrame("new", SyncStep.STEP1, b"\x00"))
    clock[0] += hub_module.PENDING_TTL / 2
    await hub.retry_pending({MALLORY})
    # Refused once past its deadline, whoever the pass was for; the other one waits on.
    assert _denied(peer, "old")
    assert not _denied(peer, "new")
    assert list(hub._pending[peer]) == ["new"]


async def test_pending_subscriptions_are_capped_on_the_instance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hub_module, "MAX_PENDING_TOTAL", 3)
    hub, _, _ = _hub()
    first, second = Peer("alice"), Peer("mallory")
    for peer in (first, second):
        hub.connect(peer)
    await _subscribe_pending(hub, first, 2)
    await _subscribe_pending(hub, second, 1)
    # Refused, without closing the connection, which carries other documents.
    await hub.handle(second, SyncFrame("one-more", SyncStep.STEP1, b"\x00"))
    assert _denied(second, "one-more")
    assert sum(len(waiting) for waiting in hub._pending.values()) == 3


async def test_invalid_state_vector_is_refused_when_stored() -> None:
    hub, _, _ = _hub()
    peer = Peer("alice")
    hub.connect(peer)
    with pytest.raises(ProtocolError):
        await hub.handle(peer, SyncFrame("later", SyncStep.STEP1, b"\xff\xff\xff"))
    assert peer not in hub._pending


async def test_one_failing_retry_does_not_stop_the_others() -> None:
    hub, authorize, _ = _hub()
    peer = Peer("alice")
    hub.connect(peer)
    for doc_id in ("broken", "fine"):
        await hub.handle(peer, SyncFrame(doc_id, SyncStep.STEP1, b"\x00"))
    authorize.failing.add("broken")
    authorize.allowed.add("fine")
    hub._rooms["fine"] = Room("fine", Doc(), 0, 0)
    await hub.retry_pending()
    assert _denied(peer, "broken")
    assert peer in hub._rooms["fine"].peers
    assert peer not in hub._pending


async def test_retry_decides_only_the_members_of_the_projected_workspace() -> None:
    hub, authorize, _ = _hub()
    alice, mallory = Peer("alice"), Peer("mallory")
    for peer in (alice, mallory):
        hub.connect(peer)
    await _subscribe_pending(hub, alice, 2)
    await _subscribe_pending(hub, mallory, 50)
    before = authorize.calls
    await hub.retry_pending({ALICE})
    # Mallory's subscriptions are not decided again for a tree Alice belongs to.
    assert authorize.calls - before == 2
