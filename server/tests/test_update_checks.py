"""Updates, presence and comments that cost more than they look, or wait to take effect."""

import asyncio
import time
import tracemalloc
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from pycrdt import Doc, Map

from tests.test_awareness import _hub_with_room
from trameo.api.sync import _size
from trameo.comments import document as comments
from trameo.comments.document import CommentError, add_comment, check_body, review
from trameo.core import update_shape
from trameo.core.update_shape import UpdateIncomplete, UpdateRefused, _Reader, shape_of
from trameo.documents.history import block_diff
from trameo.sync import ProtocolError
from trameo.sync import hub as sync_hub
from trameo.sync.protocol import (
    AwarenessEntry,
    AwarenessFrame,
    SyncFrame,
    SyncStep,
    decode_awareness,
    decode_frame,
    encode_awareness_update,
    encode_var_uint,
)
from trameo.sync.store import LoadedDoc

USER = "11111111-1111-4111-8111-111111111111"


def _uint(value: int) -> bytes:
    return bytes(encode_var_uint(value))


def test_a_value_with_a_text_nothing_closes_is_read_once() -> None:
    raw = b"[" * 200 + b'"' + b'\\"' * 30_000
    start = time.perf_counter()
    reader = _Reader(_uint(len(raw)) + raw)
    with pytest.raises(UpdateRefused):
        reader.json()
    assert time.perf_counter() - start < 1


def _text_item() -> bytes:
    # A text put first in the top-level type `content`.
    return bytes([4, 1]) + _uint(len(b"content")) + b"content" + _uint(1) + b"a"


def test_an_update_that_leaves_changes_out_is_incomplete() -> None:
    empty = b"\x00"
    # Client 9: five clocks left out, then a text.
    update = _uint(1) + _uint(2) + _uint(9) + _uint(0) + bytes([10]) + _uint(5) + _text_item()
    update += _uint(0)
    with pytest.raises(UpdateIncomplete):
        shape_of(update, empty)
    # The document has what is left out: nothing waits.
    known = _uint(1) + _uint(9) + _uint(5)
    assert shape_of(update, known).depth == 0


def test_an_update_that_deletes_what_is_not_written_yet_is_incomplete() -> None:
    update = _uint(0) + _uint(1) + _uint(9) + _uint(1) + _uint(0) + _uint(3)
    with pytest.raises(UpdateIncomplete):
        shape_of(update, b"\x00")
    assert shape_of(update, _uint(1) + _uint(9) + _uint(3)).depth == 0
    # What it deletes may be what it writes.
    doc: Doc[Any] = Doc()
    pages = doc.get("pages", type=Map)
    pages["a"] = 1
    del pages["a"]
    assert shape_of(doc.get_update(), b"\x00").depth == 0


def test_a_text_frame_is_counted_while_it_waits() -> None:
    assert _size({"type": "websocket.receive", "text": "x" * 10}) == 10
    assert _size({"type": "websocket.receive", "bytes": b"xyz"}) == 3


async def test_a_presence_that_cannot_be_sent_is_refused() -> None:
    hub, sender, other = _hub_with_room()
    payload = encode_awareness_update([AwarenessEntry(7, 1, '{"name":"\\ud800"}')])
    with pytest.raises(ProtocolError):
        await hub._on_awareness(sender, AwarenessFrame("page", payload))  # type: ignore[arg-type]
    assert other.received == []
    assert all(not own for own in hub._rooms["page"].awareness.values())


@pytest.mark.parametrize("entry", [AwarenessEntry(2**53, 1, "{}"), AwarenessEntry(7, 2**53, "{}")])
def test_a_presence_numbered_past_what_browsers_count_is_refused(entry: AwarenessEntry) -> None:
    with pytest.raises(ProtocolError):
        decode_awareness(encode_awareness_update([entry]))


def _body(node: object) -> dict[str, Any]:
    return {"type": "doc", "content": [{"type": "paragraph", "content": [node]}]}


@pytest.mark.parametrize(
    "body",
    [
        {"type": "doc", "content": [{"type": "paragraph", "content": {}}]},
        {"type": "doc", "content": [{"type": "paragraph", "content": 0}]},
        {"type": "doc", "content": [{"type": []}]},
        _body({"type": "text", "text": "a", "marks": {}}),
        _body({"type": "text", "text": "a", "marks": 0}),
        _body({"type": "text", "text": "a", "attrs": 0}),
        _body({"type": {}, "text": "a"}),
        _body({"type": "text", "text": "a", "marks": [{"type": []}]}),
        _body({"type": "text", "text": "a", "marks": [{"type": "link", "attrs": 5}]}),
        _body({"type": "text", "text": "a\ud800"}),
        _body({"type": "mention", "attrs": {"userId": "u\ud800"}}),
    ],
)
def test_a_comment_editors_cannot_draw_is_refused(body: dict[str, Any]) -> None:
    with pytest.raises(CommentError):
        check_body(body)
    doc: Doc[Any] = Doc()
    try:
        with doc.transaction():
            doc["threads"] = Map({"t": Map({"createdAt": 1.0, "createdBy": USER})})
            doc["comments"] = Map(
                {"c": Map({"thread": "t", "author": USER, "createdAt": 1.0, "body": body})}
            )
    except BaseException:  # half a surrogate pair cannot even be written
        return
    assert review(Doc(), doc.get_update(), USER, False)[0] is not None


def test_the_comments_of_a_page_have_a_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(comments, "MAX_DOCUMENT_BYTES", 4500)
    body = _body({"type": "text", "text": "a" * 1000})
    doc: Doc[Any] = Doc()
    for _ in range(3):
        add_comment(doc, USER, body)
    with pytest.raises(CommentError):
        add_comment(doc, USER, body)
    # A device is held to it as well, and may still remove.
    stored: Doc[Any] = Doc()
    stored.apply_update(doc.get_update())
    more: Doc[Any] = Doc()
    more.apply_update(doc.get_update())
    before = more.get_state()
    entries = more.get("comments", type=Map)
    first = next(iter(entries.keys()))
    entries["new"] = {
        "thread": entries[first]["thread"],
        "author": USER,
        "createdAt": 1.0,
        "body": body,
    }
    assert review(stored, more.get_update(before), USER, False)[0] == "too many comments"
    less: Doc[Any] = Doc()
    less.apply_update(doc.get_update())
    before = less.get_state()
    kept = list(less.get("comments", type=Map).keys())
    thread = less.get("comments", type=Map)[kept[0]]["thread"]
    del less.get("comments", type=Map)[kept[0]]
    del less.get("threads", type=Map)[thread]
    assert review(stored, less.get_update(before), USER, False)[0] is None


def _paragraph(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


@pytest.mark.parametrize(("count", "values"), [(632, 2), (892, 4), (1262, 8)])
def test_versions_of_a_few_repeated_blocks_are_compared_quickly(count: int, values: int) -> None:
    before = [_paragraph(str(i % values)) for i in range(count)]
    after = [_paragraph(str((count - i) % values)) for i in range(count)]
    start = time.perf_counter()
    block_diff(before, after)
    assert time.perf_counter() - start < 1


def _item(client: int, clock: int, origin: int) -> bytes:
    # One text of one unit after another one of the same client.
    return bytes([0x84]) + _uint(client) + _uint(origin) + _uint(1) + b"a"


def test_a_large_update_is_looked_at_in_little_memory() -> None:
    count = 200_000
    items = b"".join(_item(9, i, i - 1) for i in range(1, count))
    update = _uint(1) + _uint(count) + _uint(9) + _uint(0) + _text_item() + items + _uint(0)
    tracemalloc.start()
    try:
        assert shape_of(update, b"\x00").depth == 0
        assert tracemalloc.get_traced_memory()[1] < 8 * len(update)
    finally:
        tracemalloc.stop()


def test_an_update_of_too_many_clients_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(update_shape, "MAX_CLIENTS", 3)
    clients = [_uint(1) + _uint(client) + _uint(0) + _text_item() for client in range(1, 5)]
    shape_of(_uint(3) + b"".join(clients[:3]) + _uint(0), b"\x00")
    with pytest.raises(UpdateRefused):
        shape_of(_uint(4) + b"".join(clients) + _uint(0), b"\x00")


async def test_an_update_that_only_waits_is_not_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    hub, sender, other = _hub_with_room()
    stored: list[bytes] = []

    async def append(doc_id: str, payload: bytes, *args: Any) -> int:
        stored.append(payload)
        return len(stored)

    async def allow(*args: Any) -> str:
        return "allow"

    slept: list[float] = []

    async def pause(seconds: float) -> None:
        slept.append(seconds)
        for bucket in hub._cost_buckets.values():
            bucket.updated -= seconds

    monkeypatch.setattr(hub, "_store", SimpleNamespace(append=append))
    monkeypatch.setattr(hub, "_authorize", allow)
    monkeypatch.setattr(sync_hub, "COSTLY_BURST", 2)
    monkeypatch.setattr(sync_hub, "_pause", pause)
    # A text after one the document does not have.
    waiting = _uint(1) + _uint(1) + _uint(9) + _uint(1) + _item(9, 1, 0) + _uint(0)
    for _ in range(4):
        await hub._on_update(sender, SyncFrame("page", SyncStep.UPDATE, waiting))
    assert (stored, other.received) == ([], [])
    # The device is asked, once, for all it has.
    asked = [decode_frame(data) for data in sender.received]
    assert [f.step for f in asked if isinstance(f, SyncFrame)] == [SyncStep.STEP1]
    # The fourth one comes after a pause: the third is owed.
    assert sum(slept) == pytest.approx(1.0, abs=0.2)
    # Its session ends while it waits: nothing is written after it, nor waited for.
    slept.clear()
    sender.left = True  # type: ignore[attr-defined]
    await hub._on_update(sender, SyncFrame("page", SyncStep.UPDATE, waiting))
    assert slept == []
    sender.left = False  # type: ignore[attr-defined]
    # What it waited for comes, and does not wait: the device sends both again, and they are kept.
    whole = _uint(1) + _uint(2) + _uint(9) + _uint(0) + _text_item() + _item(9, 1, 0) + _uint(0)
    await hub._on_update(sender, SyncFrame("page", SyncStep.UPDATE, whole))
    assert stored == [whole]
    assert slept == []
    assert len(other.received) == 1
    # One that cannot be read is owed all the same, whoever closes the connection.
    hub._cost_buckets.clear()
    unreadable = b"\x01\x01\x4d\x05\x06\x01\x01t\x01b\x04{{{{\x00"
    with pytest.raises(ProtocolError):
        await hub._on_update(sender, SyncFrame("page", SyncStep.UPDATE, unreadable))
    (bucket,) = hub._cost_buckets.values()
    assert bucket.tokens == pytest.approx(bucket.burst - 1, abs=0.1)


async def test_held_documents_wait_then_refuse_what_was_removed() -> None:
    hub, sender, _ = _hub_with_room()
    room = hub._rooms["page"]

    async def append(*args: Any) -> int:
        return 1

    async def allow(*args: Any) -> str:
        return "allow"

    hub._store = cast(Any, SimpleNamespace(append=append))
    hub._authorize = cast(Any, allow)
    update = _uint(1) + _uint(1) + _uint(9) + _uint(0) + _text_item() + _uint(0)
    async with hub.holding(["page"]) as held:
        writing = asyncio.create_task(
            hub._on_update(sender, SyncFrame("page", SyncStep.UPDATE, update))
        )
        await asyncio.sleep(0.01)
        assert not writing.done()
        assert room.doc.get_state() == b"\x00"
        held.retire(["page", "unknown"])
    await writing
    assert room.doc.get_state() == b"\x00"
    # The device is told, and keeps what it wrote.
    assert sender.received
    assert sender in room.read_only
    # The server's own writers are told too, rather than believing it was kept.
    with pytest.raises(sync_hub.DocumentRemoved):
        await hub.apply_server_update("page", update)
    # Even once nobody has the document open.
    hub._rooms.clear()
    hub._store = cast(Any, SimpleNamespace(load=lambda _: asyncio.sleep(0, LoadedDoc(Doc(), 0, 0))))
    with pytest.raises(sync_hub.DocumentRemoved):
        await hub.apply_server_update("page", update)
    # Nor in an entry that is gone from the tree.
    hub._item_map = "pages"
    with pytest.raises(sync_hub.DocumentRemoved):
        await hub.apply_server_update("tree", update, item=uuid4())


def test_what_is_owed_adds_up() -> None:
    """Connections of one account that wait together do not go on together."""
    bucket = sync_hub.TokenBucket(2, 1.0)
    waits = [bucket.owe(1) for _ in range(5)]
    assert waits == [pytest.approx(w, abs=0.1) for w in (0, 0, 1, 2, 3)]


async def test_costly_updates_of_an_account_take_turns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its connections do not all go on together once what it owes is paid."""
    hub, sender, _ = _hub_with_room()
    hub._author_of = lambda principal: UUID(int=1)
    going: list[int] = []
    most: list[int] = []

    async def write(peer: Any, room: Any, frame: Any) -> bool:
        hub._note_cost(peer, room.doc)
        try:
            going.append(1)
            most.append(len(going))
            await asyncio.sleep(0)
            going.pop()
            return True
        finally:
            hub._admitted.discard(peer)

    async def pause(seconds: float) -> None:
        await asyncio.sleep(0)
        for bucket in hub._cost_buckets.values():
            bucket.updated -= seconds

    monkeypatch.setattr(hub, "_write", write)
    monkeypatch.setattr(sync_hub, "_pause", pause)
    monkeypatch.setattr(sync_hub, "_cost_of", lambda doc: 1000.0)
    room = hub._rooms["page"]
    peers = [type(sender)() for _ in range(8)]
    room.peers.update(peers)
    frame = SyncFrame("page", SyncStep.UPDATE, b"\x01")
    async with asyncio.timeout(5):
        await asyncio.gather(*(hub._on_update(peer, frame) for peer in peers))
    assert len(most) == 8
    assert max(most) == 1
    assert not hub._turns
