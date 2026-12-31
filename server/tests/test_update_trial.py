"""Large updates, first read in a process of their own."""

import time
from typing import Any

import pytest
from pycrdt import Doc, XmlElement, XmlFragment, XmlText

from tests.test_sync_rooms import Authorizer, Peer, Store
from trameo.core import trial
from trameo.core.update_shape import shape_of
from trameo.sync import SyncHub
from trameo.sync.protocol import SyncFrame, SyncStep
from trameo.transfer.workspace_archive import decode_state

PAGE = "7cafae6a-3771-4258-b2b7-2afcea291c18"


def _uint(value: int) -> bytes:
    out = bytearray()
    while value >= 128:
        out.append(value & 127 | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def _update(clock: int, items: list[bytes]) -> bytes:
    head = _uint(1) + _uint(len(items)) + _uint(1) + _uint(clock)
    return head + b"".join(items) + _uint(0)


def _crossing(count: int) -> tuple[bytes, bytes]:
    """Items one after the other, then as many after the first, each before one of those."""
    first = bytes([7, 1, 7]) + b"content" + bytes([6])
    chain = [bytes([0x87, 1]) + _uint(i) + bytes([6]) for i in range(count)]
    crossing = [bytes([0xC7, 1, 0, 1]) + _uint(i) + bytes([6]) for i in range(1, count + 1)]
    return _update(0, [first, *chain]), _update(count + 1, crossing)


def _page(blocks: int) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    content = doc.get("content", type=XmlFragment)
    with doc.transaction():
        for number in range(blocks):
            block = XmlElement("paragraph", {"id": str(number)})
            content.children.append(block)
            text = XmlText()
            block.children.append(text)
            text.insert(0, "Some words")
    return doc


async def _hub(store: Store) -> tuple[SyncHub, Peer]:
    hub, peer = SyncHub(store=store, authorize=Authorizer()), Peer()
    hub.connect(peer)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.STEP1, b"\x00"))
    return hub, peer


def test_items_that_follow_each_other_are_told_apart() -> None:
    chain, crossing = _crossing(50)
    assert (shape_of(chain).loose, shape_of(chain).items) == (1, 51)
    assert (shape_of(crossing).loose, shape_of(crossing).items) == (50, 50)


async def test_an_update_too_long_to_read_is_refused() -> None:
    store = Store()
    hub, peer = await _hub(store)
    chain, crossing = _crossing(6000)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, chain))
    assert len(store.updates[PAGE]) == 1
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, crossing))
    assert len(store.updates[PAGE]) == 1
    # The page is still written.
    doc: Doc[Any] = Doc()
    doc.apply_update(chain)
    before = doc.get_state()
    doc.get("content", type=XmlFragment).children.append(XmlElement("paragraph", {}))
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, doc.get_update(before)))
    assert len(store.updates[PAGE]) == 2


async def test_what_waits_for_others_is_tried_too(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store()
    hub, peer = await _hub(store)
    _, crossing = _crossing(3000)
    tried: list[int] = []

    def refuse(parts: list[bytes]) -> bool:
        tried.append(len(parts[-1]))
        return False

    monkeypatch.setattr("trameo.sync.hub.affordable", refuse)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, crossing))
    assert tried == [len(crossing)]
    assert PAGE not in store.updates or not store.updates[PAGE]


async def test_many_small_updates_are_counted_together(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store()
    hub, peer = await _hub(store)
    tried: list[int] = []

    def accept(parts: list[bytes]) -> bool:
        tried.append(len(parts[0]))
        return True

    monkeypatch.setattr("trameo.sync.hub.affordable", accept)
    monkeypatch.setattr("trameo.sync.hub.FREE_STEPS", 20_000)
    chain, _ = _crossing(500)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, chain))
    for number in range(100):
        item = bytes([0xC7, 1, 0, 1]) + _uint(number + 1) + bytes([6])
        update = _update(501 + number, [item])
        await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, update))
    assert len(store.updates[PAGE]) == 101
    # 100 items past 500 to 600 others.
    assert 2 <= len(tried) <= 4


def _long_text(size: int, cuts: int) -> tuple[bytes, bytes]:
    """A text written at once, then every other character of its start deleted."""
    doc: Doc[Any] = Doc()
    text = doc.get("content", type=XmlFragment).children.append(XmlText())
    text.insert(0, "a" * size)
    whole, before = doc.get_update(), doc.get_state()
    with doc.transaction():
        for at in range(cuts):
            del text[at : at + 1]
    return whole, doc.get_update(before)


async def test_what_is_deleted_counts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store()
    hub, peer = await _hub(store)
    tried: list[int] = []

    def accept(parts: list[bytes]) -> bool:
        tried.append(len(parts[-1]))
        return True

    monkeypatch.setattr("trameo.sync.hub.affordable", accept)
    whole, deletions = _long_text(1_000_000, 3000)
    assert (shape_of(deletions).loose, shape_of(deletions).cuts) == (0, 3000)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, whole))
    assert not tried
    for _ in range(5):
        # A device that connects again sends the same.
        await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, deletions))
    assert tried == [len(deletions)]


async def test_what_the_server_writes_is_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store()
    hub, peer = await _hub(store)
    tried: list[int] = []

    def refuse(parts: list[bytes]) -> bool:
        tried.append(len(parts[-1]))
        return False

    monkeypatch.setattr("trameo.sync.hub.affordable", refuse)
    chain, crossing = _crossing(3000)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, _page(1).get_update()))
    await hub.apply_server_update(PAGE, chain)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, crossing))
    assert tried == [len(crossing)]


async def test_a_list_cut_often_is_tried(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cutting a list of values costs more than cutting a text."""
    store = Store()
    hub, peer = await _hub(store)
    tried: list[int] = []

    def refuse(parts: list[bytes]) -> bool:
        tried.append(len(parts[-1]))
        return False

    monkeypatch.setattr("trameo.sync.hub.affordable", refuse)
    size = 1_000_000
    values = bytes([1, 1, 1, 0, 8, 1, 7]) + b"content" + _uint(size) + b"\x7e" * size + b"\x00"
    assert (shape_of(values).items, shape_of(values).values) == (1, size + 3)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, values))
    assert not tried
    ranges = b"".join(_uint(2 * at + 1) + _uint(1) for at in range(90))
    cuts = bytes([0, 1, 1]) + _uint(90) + ranges
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, cuts))
    assert tried == [len(cuts)]
    # One after the other, they end up in one item as well.
    chain = [bytes([0x88, 1]) + _uint(at) + bytes([1, 0x7E]) for at in range(100)]
    assert shape_of(_update(1, chain)).values == 2 * 99


def test_a_text_cut_too_often_is_not_taken_from_an_archive() -> None:
    doc: Doc[Any] = Doc()
    whole, deletions = _long_text(2_000_000, 12_000)
    doc.apply_update(whole)
    state = whole[:-1] + deletions[1:]
    assert shape_of(state).cuts == 12_000
    assert decode_state(state, {}) is None


async def test_a_long_page_is_accepted() -> None:
    store = Store()
    hub, peer = await _hub(store)
    await hub.handle(peer, SyncFrame(PAGE, SyncStep.UPDATE, _page(5000).get_update()))
    assert len(store.updates[PAGE]) == 1


def test_an_archive_too_long_to_read_is_made_again_from_its_json() -> None:
    chain, crossing = _crossing(6000)
    items = 12_001
    whole = _uint(1) + _uint(items) + bytes([1, 0]) + chain[5:-1] + crossing[6:-1] + b"\x00"
    assert shape_of(whole).items == items
    begun = time.monotonic()
    assert decode_state(whole, {}) is None
    assert time.monotonic() - begun < 60


def test_a_trial_that_fails_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    update = _page(10).get_update()
    assert trial.affordable([update])
    monkeypatch.setattr("trameo.core.trial.sys.executable", "/nowhere/python")
    assert not trial.affordable([update])
