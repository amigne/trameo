"""Presence (awareness) on the hub alone: relay limits (#206), state kept per page (#88)."""

import json
from typing import Any
from uuid import UUID

from pycrdt import Doc

from trameo.sync.hub import AWARENESS_BURST, Room, SyncHub
from trameo.sync.protocol import (
    AwarenessEntry,
    AwarenessFrame,
    decode_awareness,
    decode_frame,
    encode_awareness_update,
)

ALICE = UUID(int=1)


class Peer:
    def __init__(self) -> None:
        self.principal: object = "alice"
        self.received: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.received.append(data)

    def close(self) -> None:
        pass


async def _deny(*args: object) -> Any:
    return "deny"


def _update(client: int, clock: int, state: object) -> bytes:
    return encode_awareness_update([AwarenessEntry(client, clock, json.dumps(state))])


def _entries(data: bytes) -> list[AwarenessEntry]:
    frame = decode_frame(data)
    assert isinstance(frame, AwarenessFrame)
    return decode_awareness(frame.payload)


def _hub_with_room() -> tuple[SyncHub, Peer, Peer]:
    hub = SyncHub(
        store=None,  # type: ignore[arg-type]
        authorize=_deny,
        author_of=lambda principal: ALICE if principal == "alice" else None,
    )
    sender, other = Peer(), Peer()
    hub._rooms["page"] = Room("page", Doc(), 0, 0, peers={sender, other})
    return hub, sender, other


async def test_presence_updates_are_relayed() -> None:
    hub, sender, other = _hub_with_room()
    for _ in range(10):
        await hub.handle(sender, AwarenessFrame("page", _update(1, 1, {})))
    assert len(other.received) == 10
    assert sender.received == []


async def test_a_flood_of_presence_updates_is_throttled() -> None:
    hub, sender, other = _hub_with_room()
    for _ in range(AWARENESS_BURST * 5):
        await hub.handle(sender, AwarenessFrame("page", _update(1, 1, {})))
    # The burst, plus what the steady rate refilled during the loop (a few at most).
    # Some were dropped: fewer arrive than were sent.
    assert AWARENESS_BURST <= len(other.received) < AWARENESS_BURST + 10 < AWARENESS_BURST * 5
    # Each connection has its own budget, freed when it leaves.
    for _ in range(10):
        await hub.handle(other, AwarenessFrame("page", _update(2, 1, {})))
    assert len(sender.received) == 10
    await hub.disconnect(sender)  # type: ignore[arg-type]
    assert sender not in hub._awareness


async def test_the_server_says_who_is_present() -> None:
    """A client cannot show itself under another name: `user` is the account's id."""
    hub, sender, other = _hub_with_room()
    state = {"user": {"id": "someone-else", "name": "Bob"}, "cursor": None}
    await hub.handle(sender, AwarenessFrame("page", _update(7, 3, state)))
    [entry] = _entries(other.received[-1])
    assert (entry.client, entry.clock) == (7, 3)
    assert json.loads(entry.state) == {"user": {"id": str(ALICE)}, "cursor": None}


async def test_presence_is_given_on_joining_and_taken_back_on_leaving() -> None:
    hub, sender, other = _hub_with_room()
    await hub.handle(sender, AwarenessFrame("page", _update(7, 3, {"user": {}})))
    room = hub._rooms["page"]
    late = Peer()
    hub._subscribe(late, room, b"\x00")  # type: ignore[arg-type]
    assert [e.client for e in _entries(late.received[-1])] == [7]
    # Another connection cannot take or remove the client id of this one.
    await hub.handle(other, AwarenessFrame("page", _update(7, 9, None)))
    assert 7 in room.awareness[sender]  # type: ignore[index]
    await hub.disconnect(sender)  # type: ignore[arg-type]
    [gone] = _entries(late.received[-1])
    assert (gone.client, gone.clock, gone.state) == (7, 4, "null")
    assert sender not in room.awareness
