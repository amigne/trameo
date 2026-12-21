"""A sync client that does not read is closed, not left to fill memory (#562)."""

import asyncio
from typing import Any, cast

from fastapi import WebSocket

from trameo.api.sync import CLOSE_TOO_SLOW, MAX_PENDING_FRAMES, WebSocketPeer


class StalledSocket:
    """A connection whose client reads nothing: the queue only fills."""

    def __init__(self) -> None:
        self.closed: list[int] = []

    async def close(self, code: int) -> None:
        self.closed.append(code)

    async def send_bytes(self, data: bytes) -> None:  # pragma: no cover - never reached
        raise AssertionError("the writer is not running")


async def test_a_client_too_slow_is_closed_with_4008() -> None:
    socket = StalledSocket()
    peer = WebSocketPeer(cast(WebSocket, socket), object())
    for _ in range(MAX_PENDING_FRAMES):
        peer.send(b"frame")
    await asyncio.sleep(0)
    assert socket.closed == []
    # One frame too many: losing it would break convergence, so the connection ends.
    peer.send(b"one too many")
    await asyncio.sleep(0)
    assert socket.closed == [CLOSE_TOO_SLOW]
    # Once closing, frames are dropped and the close is not repeated.
    peer.send(b"after")
    peer.close()
    await asyncio.sleep(0)
    assert socket.closed == [CLOSE_TOO_SLOW]


async def test_a_close_on_a_socket_already_gone_is_ignored() -> None:
    class Gone(StalledSocket):
        async def close(self, code: int) -> None:
            raise RuntimeError("websocket already closed")

    peer = WebSocketPeer(cast(Any, Gone()), object())
    peer.close_unauthorized()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
