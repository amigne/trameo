"""Requests and changes whose cost must stay in line with their size, and what other people's
devices receive."""

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest
from pycrdt import Array, Doc, Map, Text

from tests.test_awareness import _entries, _hub_with_room, _update
from trameo.api import sync
from trameo.api.sync import WebSocketPeer
from trameo.comments.document import (
    MAX_TIME_MS,
    CommentError,
    check_body,
    mentioned,
    plain_text,
    read_threads,
    review,
)
from trameo.documents.automation_ops import MAX_FILLED, render_template
from trameo.documents.page_lists import open_tasks
from trameo.documents.tree import (
    MAX_ANCESTORS,
    TagIndex,
    ancestors_of,
    effective_parents,
    pages_under,
    read_tree,
)
from trameo.sync import ProtocolError
from trameo.sync.protocol import AwarenessEntry, AwarenessFrame, encode_awareness_update
from trameo.transfer.workspace_archive import encode_value, remap_in_place

USER = "11111111-1111-4111-8111-111111111111"


def _within(seconds: float, call: Callable[[], Any]) -> Any:
    start = time.perf_counter()
    result = call()
    assert time.perf_counter() - start < seconds
    return result


# --- Presence -----------------------------------------------------------------------------

POSITION = {"type": None, "tname": "content", "item": {"client": 5, "clock": 3}, "assoc": 0}


async def _relayed(state: object) -> Any:
    hub, sender, other = _hub_with_room()
    await hub._on_awareness(sender, AwarenessFrame("page", _update(7, 1, state)))  # type: ignore[arg-type]
    return json.loads(_entries(other.received[-1])[0].state)


async def test_a_selection_is_relayed_as_it_is() -> None:
    cursor = {"anchor": POSITION, "head": {"type": {"client": 1, "clock": 0}}}
    assert (await _relayed({"user": {}, "cursor": cursor}))["cursor"] == cursor
    assert (await _relayed({"user": {}, "cursor": None}))["cursor"] is None
    assert "cursor" not in await _relayed({"user": {}})


@pytest.mark.parametrize(
    "cursor",
    [
        {},
        5,
        {"anchor": POSITION},
        {"anchor": {}, "head": {}},
        {"anchor": POSITION, "head": {"item": {"client": 1}}},
        {"anchor": POSITION, "head": {"item": {"client": 1, "clock": 1.5}}},
        {"anchor": POSITION, "head": {"item": {"client": 1, "clock": -1}}},
        {"anchor": POSITION, "head": {"tname": 4}},
    ],
)
async def test_a_selection_editors_cannot_read_is_not_relayed(cursor: object) -> None:
    for state in ({"user": {}, "cursor": cursor}, {"cursor": cursor}):
        assert (await _relayed(state))["cursor"] is None


@pytest.mark.parametrize("state", ["NaN", '{"user":{},"x":1e999}', "[" * 200_000])
async def test_a_presence_browsers_cannot_read_is_refused(state: str) -> None:
    hub, sender, other = _hub_with_room()
    payload = encode_awareness_update([AwarenessEntry(7, 1, state)])
    with pytest.raises(ProtocolError):
        await hub._on_awareness(sender, AwarenessFrame("page", payload))  # type: ignore[arg-type]
    assert other.received == []


# --- Frames waiting to be sent --------------------------------------------------------------


class _Socket:
    def __init__(self) -> None:
        self.taking = asyncio.Event()
        self.closed: int | None = None

    async def send_bytes(self, data: bytes) -> None:
        await self.taking.wait()

    async def close(self, code: int) -> None:
        self.closed = code


async def test_nothing_is_read_from_a_client_that_takes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sync, "PAUSE_READING_BYTES", 1000)
    monkeypatch.setattr(sync, "MAX_PENDING_BYTES", 5000)
    socket = _Socket()
    peer = WebSocketPeer(socket, principal=None)  # type: ignore[arg-type]
    writer = asyncio.create_task(peer.run_writer())
    peer.send(b"x" * 900)
    await asyncio.wait_for(peer.drained(), 1)
    peer.send(b"x" * 900)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(peer.drained(), 0.05)
    socket.taking.set()
    await asyncio.wait_for(peer.drained(), 1)
    # One frame is sent whatever its size; those that pile up after it close the connection.
    socket.taking.clear()
    peer.send(b"x" * 9000)
    await asyncio.sleep(0)
    assert socket.closed is None
    peer.send(b"x")
    await asyncio.sleep(0.01)
    assert socket.closed == sync.CLOSE_TOO_SLOW
    await asyncio.wait_for(peer.drained(), 1)
    writer.cancel()


# --- Tree -----------------------------------------------------------------------------------


def _chain(count: int) -> tuple[Doc[Any], list[UUID]]:
    doc: Doc[Any] = Doc()
    ids = [UUID(int=n + 1) for n in range(count)]
    doc["pages"] = pages = Map()
    with doc.transaction():
        for n, page in enumerate(ids):
            parent = str(ids[n - 1]) if n else None
            pages[str(page)] = Map({"kind": "page", "parent": parent, "title": Text("p")})
    return doc, ids


def test_ancestors_of_a_deep_tree() -> None:
    doc, ids = _chain(4000)
    nodes = {node.id: node for node in read_tree(doc)}
    assert ancestors_of(nodes, ids[3]) == [ids[2], ids[1], ids[0]]
    assert ancestors_of(nodes, UUID(int=9999)) == []
    every = _within(3, lambda: [ancestors_of(nodes, page) for page in ids])
    assert max(len(above) for above in every) == MAX_ANCESTORS
    parents = effective_parents(list(nodes.values()))
    assert _within(1, lambda: pages_under(ids[10], parents)) == set(ids[10:])


async def test_open_tasks_under_a_page_of_a_deep_tree() -> None:
    doc, ids = _chain(4000)

    async def empty(_: str) -> Doc[Any]:
        return Doc()

    start = time.perf_counter()
    assert await open_tasks(doc, empty, scope=ids[0]) == []
    assert time.perf_counter() - start < 3


def test_tags_of_a_page() -> None:
    ids = [UUID(int=n) for n in range(20_000)]
    index = TagIndex([], {tag: tag for tag in ids})
    assert _within(1, lambda: index.resolve((*ids, *ids))) == ids


# --- Templates ------------------------------------------------------------------------------


def test_variables_repeated_in_a_template_have_a_limit() -> None:
    block = {
        "type": "paragraph",
        "content": [{"type": "text", "text": "{{title}} " * 5000}],
    }
    blocks = render_template(
        UUID(int=1), lambda _: {"content": [block]}, lambda _: None, {"title": "t" * 500}
    )
    text = blocks[0]["content"][0]["text"]
    assert len(text) < MAX_FILLED + 100_000
    assert text.startswith("t" * 500)
    assert text.endswith("{{title}} ")


# --- Long arrays -----------------------------------------------------------------------------


def test_a_long_array_is_read_at_once() -> None:
    doc: Doc[Any] = Doc()
    doc["m"] = root = Map()
    root["short"] = Array([str(UUID(int=1)), 2])
    root["long"] = Array([])
    with doc.transaction():
        for n in range(20_000):
            root["long"].insert(0, n)
    value = _within(2, lambda: encode_value(root["long"]))
    assert len(value["array"]) == 20_000
    ids = {str(UUID(int=1)): str(UUID(int=2))}
    assert _within(1, lambda: remap_in_place(root, ids))
    assert root["short"].to_py() == [str(UUID(int=2)), 2]


# --- Comments --------------------------------------------------------------------------------


def _comments(**fields: object) -> tuple[Doc[Any], bytes]:
    doc: Doc[Any] = Doc()
    body = {"type": "doc", "content": [{"type": "paragraph"}]}
    comment = {"thread": "t", "author": USER, "createdAt": 1.0, "body": body, **fields}
    with doc.transaction():
        doc["threads"] = Map({"t": Map({"createdAt": 1.0, "createdBy": USER})})
        doc["comments"] = Map({"c": Map(comment)})
    return doc, doc.get_update()


def _body(node: object) -> dict[str, Any]:
    return {"type": "doc", "content": [{"type": "paragraph", "content": [node]}]}


MENTION = {"type": "mention", "attrs": {"userId": USER, "label": "Bob"}}


def test_ordinary_comments_are_accepted() -> None:
    marked = {
        "type": "text",
        "text": "a",
        "marks": [{"type": "link", "attrs": {"href": "https://example.org"}}],
    }
    for node in (MENTION, marked, {"type": "hardBreak"}):
        assert review(Doc(), _comments(body=_body(node))[1], USER, False)[0] is None
        assert check_body(_body(node)) if node["type"] != "hardBreak" else True


@pytest.mark.parametrize(
    "fields",
    [
        {"createdAt": -2e14},
        {"editedAt": -2e14},
        {"body": _body({"type": "text", "text": "a", "content": 5})},
        {"body": _body({"type": "text", "text": "a", "content": [{"type": "mention"}]})},
        {"body": _body({"type": "text", "text": "a", "attrs": 5})},
        {"body": _body({"type": "text", "text": "a", "marks": 5})},
        {"body": _body({"type": "mention", "attrs": {"userId": "x" * 200}})},
        {"body": _body({"type": "mention", "attrs": {"userId": "a\0b"}})},
    ],
)
def test_a_malformed_comment_is_refused_and_read_without_error(fields: dict[str, Any]) -> None:
    doc, update = _comments(**fields)
    assert review(Doc(), update, USER, False)[0] is not None
    # One stored by an earlier version.
    for thread in read_threads(doc):
        for comment in thread.comments:
            assert 0 <= comment.created_at_ms <= MAX_TIME_MS
            assert (comment.edited_at_ms or 0) >= 0
            assert all(len(user) <= 64 for user in mentioned(comment.body))
            assert "\0" not in plain_text(comment.body)


def test_the_text_of_a_comment_holds_no_nul() -> None:
    assert plain_text(_body({"type": "text", "text": "a\0b"})) == "ab"
    with pytest.raises(CommentError):
        check_body(_body({"type": "text", "text": "a", "marks": {"a": 1}}))
