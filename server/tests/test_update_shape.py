"""Updates nested past what any editor produces, or that come before what they depend on."""

import random
from typing import Any

import pytest
from pycrdt import Doc, Map, XmlElement, XmlFragment, XmlText

from tests.test_sync_rooms import Store
from trameo.core.update_shape import (
    MAX_TYPE_DEPTH,
    MAX_VALUE_DEPTH,
    UpdateIncomplete,
    UpdateRefused,
    shape_of,
)
from trameo.sync import SyncHub
from trameo.sync.touched import MAX_NESTED
from trameo.transfer.workspace_archive import ROOT_TYPES


def _value(depth: int) -> bytes:
    """An update setting a value nested `depth` times, which is not built."""
    size = bytearray()
    for name in (b"pages", b"a"):
        size += bytes([len(name)]) + name
    head = bytes([1, 1, 1, 0, 0x28, 1]) + bytes(size) + bytes([1])
    return head + b"\x75\x01" * depth + b"\x7e" + b"\x00"


def _nested(depth: int) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    node: Any = doc.get("pages", type=Map)
    with doc.transaction():
        for _ in range(depth):
            node["a"] = Map()
            node = node["a"]
    return doc


def test_a_value_nested_too_deep_is_refused() -> None:
    fine = _value(MAX_VALUE_DEPTH)
    doc: Doc[Any] = Doc()
    doc.apply_update(fine)
    assert shape_of(fine).depth == 0
    for depth in (MAX_VALUE_DEPTH + 1, 200_000):
        with pytest.raises(UpdateRefused):
            shape_of(_value(depth))


def test_shared_types_nested_too_deep_are_refused() -> None:
    assert shape_of(_nested(MAX_TYPE_DEPTH).get_update()).depth == MAX_TYPE_DEPTH
    with pytest.raises(UpdateRefused):
        shape_of(_nested(MAX_TYPE_DEPTH + 1).get_update())


def test_other_top_level_types_are_refused() -> None:
    doc: Doc[Any] = Doc()
    doc.get("elsewhere", type=Map)["a"] = 1
    assert shape_of(doc.get_update(), roots=None).depth == 0
    with pytest.raises(UpdateRefused):
        shape_of(doc.get_update(), roots=ROOT_TYPES)


def _edit(doc: Doc[Any], r: random.Random) -> None:
    node: Any = doc.get("content", type=XmlFragment)
    while len(node.children) and r.random() < 0.6:
        child = node.children[r.randrange(len(node.children))]
        if isinstance(child, XmlText):
            attrs = {"bold": {"a": 1}} if r.random() < 0.3 else None
            child.insert(r.choice([0, len(child)]), r.choice(["a", "é😀"]), attrs)
            return
        node = child
    size = len(node.children)
    if size and r.random() < 0.2:
        del node.children[r.randrange(size)]
    else:
        new = XmlElement("p", {"id": "1"}) if r.random() < 0.6 else XmlText("t")
        node.children.insert(r.randint(0, size), new)


def test_the_updates_of_people_writing_together_are_accepted() -> None:
    for seed in range(30):
        r = random.Random(seed)  # noqa: S311
        docs: list[Doc[Any]] = [Doc() for _ in range(3)]
        for _ in range(60):
            doc, other = r.choice(docs), r.choice(docs)
            before = doc.get_state()
            with doc.transaction():
                for _ in range(r.randint(1, 4)):
                    _edit(doc, r)
            shape_of(doc.get_update(before), before, ROOT_TYPES)
            state = other.get_state()
            update = doc.get_update(state)
            shape_of(update, state, ROOT_TYPES)
            other.apply_update(update)


def _hub() -> SyncHub:
    async def allow(*_: Any) -> Any:
        return "allow"

    return SyncHub(Store(), allow, item_map="pages", roots=ROOT_TYPES)  # type: ignore[arg-type]


async def _held(hub: SyncHub) -> Doc[Any]:
    room = await hub._acquire("doc")
    return room.doc


async def test_types_put_deeper_one_update_after_the_other_are_removed() -> None:
    hub = _hub()
    doc = await _held(hub)
    source: Doc[Any] = Doc()
    node: Any = source.get("pages", type=Map)
    node["kept"] = Map({"title": "x"})
    for _ in range(6):
        with source.transaction():
            for _ in range(100):
                node["a"] = Map()
                node = node["a"]
        await hub.apply_server_update("doc", source.get_update(doc.get_state()))
    depth = 0
    found: Any = doc.get("pages", type=Map)
    assert found["kept"]["title"] == "x"
    while "a" in found:
        found, depth = found["a"], depth + 1
    assert depth < MAX_NESTED


async def test_a_change_that_comes_too_early_is_left_out() -> None:
    hub = _hub()
    doc = await _held(hub)
    source: Doc[Any] = Doc()
    text = source.get("content", type=XmlFragment).children.append(XmlText("a"))
    state = source.get_state()
    first = source.get_update()
    text.insert(1, "b")
    with pytest.raises(UpdateIncomplete):
        shape_of(source.get_update(state), doc.get_state())
    await hub.apply_server_update("doc", source.get_update(state))
    # Nothing waits for what it depends on to take effect later.
    await hub.apply_server_update("doc", first)
    assert str(doc.get("content", type=XmlFragment)) == "a"
    await hub.apply_server_update("doc", source.get_update(doc.get_state()))
    assert str(doc.get("content", type=XmlFragment)) == "ab"


async def test_an_update_nested_too_deep_is_not_applied() -> None:
    hub = _hub()
    doc = await _held(hub)
    with pytest.raises(ValueError, match="refused"):
        await hub.apply_server_update("doc", _value(20_000))
    assert not list(doc.get("pages", type=Map).keys())
