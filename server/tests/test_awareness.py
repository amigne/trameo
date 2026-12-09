"""Awareness relay limits (#206), on the hub alone."""

from typing import Any

from pycrdt import Doc

from trameo.sync.hub import AWARENESS_BURST, Room, SyncHub
from trameo.sync.protocol import AwarenessFrame


class Peer:
    def __init__(self) -> None:
        self.principal: object = None
        self.received: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.received.append(data)

    def close(self) -> None:
        pass


async def _deny(*args: object) -> Any:
    return "deny"


def _hub_with_room() -> tuple[SyncHub, Peer, Peer]:
    hub = SyncHub(store=None, authorize=_deny)  # type: ignore[arg-type]
    sender, other = Peer(), Peer()
    hub._rooms["page"] = Room("page", Doc(), 0, 0, peers={sender, other})
    return hub, sender, other


async def test_presence_updates_are_relayed() -> None:
    hub, sender, other = _hub_with_room()
    for _ in range(10):
        await hub.handle(sender, AwarenessFrame("page", b"\x01"))
    assert len(other.received) == 10
    assert sender.received == []


async def test_a_flood_of_presence_updates_is_throttled() -> None:
    hub, sender, other = _hub_with_room()
    for _ in range(AWARENESS_BURST * 5):
        await hub.handle(sender, AwarenessFrame("page", b"\x01"))
    # The burst, plus what the steady rate refilled during the loop (a few at most).
    assert AWARENESS_BURST <= len(other.received) < AWARENESS_BURST + 10
    assert hub.awareness_dropped > 0
    # Each connection has its own budget, freed when it leaves.
    for _ in range(10):
        await hub.handle(other, AwarenessFrame("page", b"\x02"))
    assert len(sender.received) == 10
    await hub.disconnect(sender)  # type: ignore[arg-type]
    assert sender not in hub._awareness
