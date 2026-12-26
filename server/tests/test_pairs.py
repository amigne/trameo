"""Characters of two UTF-16 units cut by a change (`core/pairs.py`): the server holds the
same text as Yjs. The updates below come from Yjs 13.6.33, with the text it ends with."""

import time
from typing import Any

import pytest
from pycrdt import Doc, Map, Text

from trameo.core.pairs import Pairs, admit, settled
from trameo.core.update_shape import UpdateRefused, shape_of
from trameo.sync.hub import SyncHub
from trameo.sync.protocol import SyncFrame, SyncStep, decode_frame, encode_var_uint
from trameo.sync.store import LoadedDoc

GRIN = "\U0001f600"
CASES = {
    "second half deleted": (["010101000401017404f09f988000", "000101010101"], "\ufffd"),
    "first half deleted": (["010101000401017404f09f988000", "000101010001"], "\ufffd"),
    "text put inside": (
        ["010102000401017404f09f988000", "01010202c402000201015800"],
        "\ufffdX\ufffd",
    ),
    "emoji put inside by another device": (
        ["010102000401017404f09f988000", "01010100c40200020104f09f988000"],
        f"\ufffd{GRIN}\ufffd",
    ),
    "first of two": (
        ["010101000401017408f09f9880f09f988000", "01010200c401000101015800"],
        f"\ufffdX\ufffd{GRIN}",
    ),
    "deleted once followed": (
        ["010101000401017404f09f988000", "01010200840101015800", "000101010001"],
        "\ufffdX",
    ),
    "deleted, then written before": (
        ["010101000401017404f09f988000", "000101010001", "01010102c401000101015800"],
        "X\ufffd",
    ),
}


def replay(doc: Doc[Any], pairs: Pairs, update: bytes) -> Doc[Any]:
    """One update after the other, as the hub applies them."""
    doc, after, update = admit(doc, pairs, update)
    pairs._low = after._low
    doc.apply_update(update)
    return doc


def _text(doc: Doc[Any]) -> str:
    return str(doc.get("t", type=Text))


@pytest.fixture(params=CASES.values(), ids=CASES.keys())
def case(request: pytest.FixtureRequest) -> tuple[list[bytes], str]:
    updates, text = request.param
    return [bytes.fromhex(update) for update in updates], text


def test_same_text_as_yjs(case: tuple[list[bytes], str]) -> None:
    updates, text = case
    doc, pairs = Doc[Any](), Pairs()
    for update in updates:
        doc = replay(doc, pairs, update)
    assert _text(doc) == text


def test_same_text_from_a_snapshot(case: tuple[list[bytes], str]) -> None:
    """The document written and read again between two updates."""
    updates, text = case
    state = Doc[Any]().get_update()
    for update in updates:
        doc = Doc[Any]()
        doc.apply_update(state)
        state = replay(doc, Pairs(state), update).get_update()
    doc = Doc[Any]()
    doc.apply_update(state)
    assert _text(doc) == text


def test_whole_characters_are_left_alone() -> None:
    source = Doc[Any]()
    text = source.get("t", type=Text)
    states = [source.get_state()]
    updates = []
    for at, part in ((0, f"é{GRIN}b"), (0, "a"), (len(f"aé{GRIN}".encode()), GRIN)):
        text.insert(at, part)
        updates.append(source.get_update(states[-1]))
        states.append(source.get_state())
    doc, pairs = Doc[Any](), Pairs()
    for update in updates:
        same, _, ready = admit(doc, pairs, update)
        assert same is doc
        assert ready == update
        doc.apply_update(ready)
    assert _text(doc) == _text(source) == f"aé{GRIN}{GRIN}b"


class _Peer:
    def __init__(self) -> None:
        self.principal = "alice"
        self.received: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.received.append(data)

    def close(self) -> None:
        pass


class _Store:
    def __init__(self) -> None:
        self.updates: list[bytes] = []

    async def load(self, doc_id: str) -> LoadedDoc:
        doc = Doc[Any]()
        ready, pairs = settled(self.updates)
        for update in ready:
            doc.apply_update(update)
        return LoadedDoc(doc, len(self.updates), 0, pairs)

    async def append(self, doc_id: str, payload: bytes, *args: Any) -> int:
        self.updates.append(payload)
        return len(self.updates)

    async def snapshot(self, *args: Any) -> None:
        pass


async def _allow(principal: object, doc_id: str, action: str) -> str:
    return "allow"


async def test_devices_and_server_agree(case: tuple[list[bytes], str]) -> None:
    """What the hub holds, stores, sends to the others and to a newcomer."""
    updates, text = case
    store = _Store()
    hub = SyncHub(store=store, authorize=_allow)  # type: ignore[arg-type]
    writer, reader = _Peer(), _Peer()
    for peer in (writer, reader):
        hub.connect(peer)
        await hub.handle(peer, SyncFrame("page", SyncStep.STEP1, b"\x00"))
    reader.received.clear()
    for update in updates:
        await hub.handle(writer, SyncFrame("page", SyncStep.UPDATE, update))
    loaded = hub.loaded_doc("page")
    assert loaded is not None
    assert _text(loaded) == text
    assert _text((await store.load("page")).doc) == text

    received = [decode_frame(message) for message in reader.received]
    assert [f.payload for f in received if isinstance(f, SyncFrame)] == store.updates

    late = _Peer()
    hub.connect(late)
    await hub.handle(late, SyncFrame("page", SyncStep.STEP1, b"\x00"))
    first = decode_frame(late.received[0])
    assert isinstance(first, SyncFrame)
    doc = Doc[Any]()
    doc.apply_update(first.payload)
    assert _text(doc) == text


async def test_a_refused_change_leaves_the_document(case: tuple[list[bytes], str]) -> None:
    updates, _ = case
    refuse = False

    async def check(principal: object, doc_id: str, doc: Doc[Any], update: bytes) -> bytes | None:
        return None if refuse else update

    store = _Store()
    hub = SyncHub(store, _allow, check=check)  # type: ignore[arg-type]
    peer = _Peer()
    hub.connect(peer)
    await hub.handle(peer, SyncFrame("page", SyncStep.STEP1, b"\x00"))
    for update in updates[:-1]:
        await hub.handle(peer, SyncFrame("page", SyncStep.UPDATE, update))
    before = hub.loaded_doc("page")
    assert before is not None
    text, count = _text(before), len(store.updates)
    refuse = True
    await hub.handle(peer, SyncFrame("page", SyncStep.UPDATE, updates[-1]))
    after = hub.loaded_doc("page")
    assert after is not None
    assert (_text(after), len(store.updates)) == (text, count)


def test_updates_stored_out_of_order_are_read_the_same() -> None:
    """As versions before 0.4.2 kept them: the second waits for the first."""
    source = Doc[Any]()
    text = source.get("t", type=Text)
    updates = []
    for part in ("a" + GRIN, GRIN):
        before = source.get_state()
        text.insert(len(str(text).encode()), part)
        updates.append(source.get_update(before))
    doc, pairs = Doc[Any](), Pairs()
    for update in reversed(updates):
        doc = replay(doc, pairs, update)
    client = next(iter(pairs._low))
    assert list(pairs._low[client]) == [2, 4]
    # Its first emoji loses its second half.
    cut = bytes([0, 1]) + bytes(encode_var_uint(client)) + bytes([1, 2, 1])
    assert _text(replay(doc, pairs, cut)) == f"a\ufffd{GRIN}"


def test_read_at_once_as_one_by_one(case: tuple[list[bytes], str]) -> None:
    updates, text = case
    one, pairs = Doc[Any](), Pairs()
    for update in updates:
        one = replay(one, pairs, update)
    ready, left = settled(updates)
    doc = Doc[Any]()
    for update in ready:
        doc.apply_update(update)
    assert _text(doc) == text
    assert doc.get_update() == one.get_update()
    assert left._low == {client: lows for client, lows in pairs._low.items() if lows}


def test_many_cuts_are_read_in_one_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    """The document is not made again for each of them."""
    source = Doc[Any]()
    source.get("t", type=Text).insert(0, GRIN * 100)
    client = source.client_id
    cuts = [
        bytes([0, 1]) + encode_var_uint(client) + bytes([1]) + encode_var_uint(2 * i + 1) + b"\x01"
        for i in range(100)
    ]
    monkeypatch.setattr("trameo.core.pairs.Doc", None)
    ready, pairs = settled([source.get_update(), *cuts])
    doc = Doc[Any]()
    for update in ready:
        doc.apply_update(update)
    assert _text(doc) == "\ufffd" * 100
    assert not pairs._low


def _emoji(client: int, clock: int, count: int, raw: bytes | None = None) -> bytes:
    """A text of a client after its earlier one, as an update."""
    data = GRIN.encode() * count if raw is None else raw
    if clock:
        place = b"\x84" + encode_var_uint(client) + encode_var_uint(clock - 1)
    else:
        place = b"\x04\x01\x01t"
    head = b"\x01\x01" + encode_var_uint(client) + encode_var_uint(clock)
    return head + place + encode_var_uint(len(data)) + data + b"\x00"


def test_cutting_many_of_many_stays_short() -> None:
    doc, pairs = Doc[Any](), Pairs()
    doc = replay(doc, pairs, _emoji(1, 0, 400_000))
    count = 10_000
    cut = b"\x00\x01\x01" + encode_var_uint(count)
    cut += b"".join(encode_var_uint(2 * i + 1) + b"\x01" for i in range(count))
    look = pairs.look(cut)
    assert look is not None
    started = time.perf_counter()
    after, _ = pairs.settle(look, cut, doc.get_state())
    # Seconds when each was taken out on its own.
    assert time.perf_counter() - started < 0.5
    assert len(after._low[1]) == 390_000
    # The update may still be refused: nothing changed yet.
    assert len(pairs._low[1]) == 400_000


def test_what_is_sent_again_is_not_read_again() -> None:
    """Known text sent again as if it were emoji: Yjs keeps what it has."""
    updates = [_emoji(1, 0, 0, b"x" * 1000), _emoji(1, 1000, 3), _emoji(1, 0, 250)]
    ready, pairs = settled(updates)
    doc = Doc[Any]()
    for update in ready:
        doc.apply_update(update)
    assert _text(doc) == "x" * 1000 + GRIN * 3
    assert list(pairs._low[1]) == [1001, 1003, 1005]


def test_what_the_document_has_cuts_nothing() -> None:
    """Something removed, sent for the second half of a character already there."""
    updates = [_emoji(1, 0, 1), bytes.fromhex("01010101000100")]
    ready, pairs = settled(updates)
    one, each = Doc[Any](), Pairs()
    doc = Doc[Any]()
    for stored, update in zip(updates, ready, strict=True):
        one = replay(one, each, stored)
        doc.apply_update(update)
    assert _text(doc) == _text(one) == GRIN
    assert list(pairs._low[1]) == list(each._low[1]) == [1]


@pytest.mark.parametrize("depth", [50, 120])
def test_a_deep_value_stored_before_its_limit_is_still_read(depth: int) -> None:
    """Refused from a device since 0.4.2, but already in some documents."""
    value: Any = "x"
    for _ in range(depth):
        value = [value]
    doc: Doc[Any] = Doc()
    doc.get("m", type=Map)["deep"] = value
    doc.get("t", type=Text).insert(0, f"{GRIN} hi")
    updates, _ = settled([doc.get_update()])
    again: Doc[Any] = Doc()
    for update in updates:
        again.apply_update(update)
    assert str(again.get("t", type=Text)) == f"{GRIN} hi"
    assert again.get("m", type=Map)["deep"] == value


def test_a_change_is_admitted_next_to_a_deep_value() -> None:
    """The document is read again when a change cuts one of its characters."""
    value: Any = "x"
    for _ in range(120):
        value = [value]
    deep: Doc[Any] = Doc(client_id=5)
    deep.get("m", type=Map)["deep"] = value
    first, cut = CASES["second half deleted"][0]
    doc: Doc[Any] = Doc()
    pairs = Pairs()
    for update in (deep.get_update(), bytes.fromhex(first), bytes.fromhex(cut)):
        doc, pairs, ready = admit(doc, pairs, update)
        doc.apply_update(ready)
    assert str(doc.get("t", type=Text)) == CASES["second half deleted"][1]
    assert doc.get("m", type=Map)["deep"] == value
    # A device still cannot send one.
    with pytest.raises(UpdateRefused):
        shape_of(deep.get_update())
