"""A sync client that does not read is closed, not left to fill memory (#562)."""

import asyncio
import contextlib
import socket
from typing import Any, cast

import pytest
import uvicorn
import websockets
from fastapi import FastAPI, WebSocket

from trameo.api import sync
from trameo.api.sync import (
    CLOSE_TOO_SLOW,
    MAX_PENDING_FRAMES,
    Inbox,
    WebSocketPeer,
    answer,
)
from trameo.sync.protocol import SyncStep, encode_sync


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


class Failing(StalledSocket):
    async def send_bytes(self, data: bytes) -> None:
        raise RuntimeError("connection lost")


async def test_nothing_waits_for_a_client_whose_connection_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sync, "PAUSE_READING_BYTES", 10)
    peer = WebSocketPeer(cast(Any, Failing()), object())
    peer.send(b"x" * 100)
    with pytest.raises(RuntimeError):
        await peer.run_writer()
    await asyncio.wait_for(peer.drained(), 1)
    peer.send(b"x" * 100)
    await asyncio.wait_for(peer.drained(), 1)


@contextlib.asynccontextmanager
async def _serving(answers: int, size: int, done: asyncio.Event) -> Any:
    """A real server: each frame received is answered by `answers` frames of `size` bytes."""
    app = FastAPI()

    @app.websocket("/")
    async def endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        peer = WebSocketPeer(websocket, object())
        inbox = Inbox(websocket, peer)
        tasks = [asyncio.create_task(inbox.run()), asyncio.create_task(peer.run_writer())]
        try:
            while (await inbox.next())["type"] != "websocket.disconnect":
                for _ in range(answers):
                    peer.send(b"x" * size)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            done.set()

    with socket.socket() as listening:
        listening.bind(("127.0.0.1", 0))
        config = uvicorn.Config(
            app, log_level="error", ws_ping_interval=0.3, ws_ping_timeout=0.6, lifespan="off"
        )
        server = uvicorn.Server(config)
        serving = asyncio.create_task(server.serve([listening]))
        while not server.started:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        try:
            yield f"ws://127.0.0.1:{listening.getsockname()[1]}/"
        finally:
            server.should_exit = True
            await serving


async def test_a_slow_client_gets_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync, "PAUSE_READING_BYTES", 100_000)
    done = asyncio.Event()
    async with (
        _serving(1, 50_000, done) as url,
        websockets.connect(url, max_queue=2, ping_interval=None) as client,
    ):
        for _ in range(200):
            await client.send(b"next")
        for _ in range(200):
            assert len(await client.recv()) == 50_000
            await asyncio.sleep(0.015)


async def test_a_client_that_leaves_with_much_left_to_send_is_forgotten(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sync, "PAUSE_READING_BYTES", 1000)
    done = asyncio.Event()
    async with _serving(20, 500_000, done) as url:
        client = await websockets.connect(url, max_queue=1, ping_interval=None)
        for _ in range(3):
            await client.send(b"next")
        await client.recv()
        client.transport.abort()
        await asyncio.wait_for(done.wait(), 5)


async def test_what_was_received_before_a_close_is_not_read_after_it() -> None:
    """A session that ends while its frames wait: none of them is handled any more."""

    class Talking(StalledSocket):
        left = 3

        async def receive(self) -> dict[str, Any]:
            if not self.left:
                await asyncio.Event().wait()
            self.left -= 1
            frame = encode_sync("page", SyncStep.UPDATE, b"\x00\x00")
            return {"type": "websocket.receive", "bytes": frame}

    handled: list[object] = []

    class Hub:
        async def handle(self, peer: WebSocketPeer, frame: object) -> None:
            handled.append(frame)
            # The session is closed from elsewhere meanwhile.
            peer.close_unauthorized()

    peer = WebSocketPeer(Talking(), principal=None)  # type: ignore[arg-type]
    inbox = Inbox(Talking(), peer)  # type: ignore[arg-type]
    reading = asyncio.create_task(inbox.run())
    async with asyncio.timeout(5):
        assert await answer(Hub(), peer, inbox) is None  # type: ignore[arg-type]
    reading.cancel()
    assert len(handled) == 1
