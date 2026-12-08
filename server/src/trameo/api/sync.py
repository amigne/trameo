"""WebSocket entry point `/sync`: one connection per client, several multiplexed documents."""

import asyncio
import contextlib
import logging
from typing import Final

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import text

from trameo.api.security import COOKIE
from trameo.identity import IdentityService
from trameo.sync import ProtocolError, SyncHub, decode_frame

logger = logging.getLogger(__name__)
router = APIRouter()

# Close codes (range 4000-4999 reserved for applications)
CLOSE_PROTOCOL_ERROR: Final = 1002
CLOSE_UNSUPPORTED: Final = 1003
CLOSE_UNAUTHORIZED: Final = 4401
CLOSE_TOO_SLOW: Final = 4008
# Rights or session changed: the client reconnects and is authorized again.
CLOSE_RIGHTS_CHANGED: Final = 4409
# Another restore generation (ADR 0019): the reason holds the current one; the client
# discards its local copies instead of pushing them.
CLOSE_GENERATION: Final = 4410

# Frames waiting to be sent beyond which the client is deemed too slow.
MAX_PENDING_FRAMES: Final = 1024


class WebSocketPeer:
    def __init__(self, websocket: WebSocket, principal: object) -> None:
        self.principal = principal
        self._ws = websocket
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(MAX_PENDING_FRAMES)
        self._closing: asyncio.Task[None] | None = None

    def send(self, data: bytes) -> None:
        if self._closing is not None:
            return
        try:
            self._queue.put_nowait(data)
        except asyncio.QueueFull:
            # Losing a frame would break convergence: close, the client will sync again.
            logger.warning("sync: client too slow, connection closed")
            self._close(CLOSE_TOO_SLOW)

    def close(self) -> None:
        self._close(CLOSE_RIGHTS_CHANGED)

    def _close(self, code: int) -> None:
        if self._closing is None:
            self._closing = asyncio.create_task(self._safe_close(code))

    async def _safe_close(self, code: int) -> None:
        with contextlib.suppress(RuntimeError):
            await self._ws.close(code)

    async def run_writer(self) -> None:
        while True:
            data = await self._queue.get()
            await self._ws.send_bytes(data)


async def _generation(websocket: WebSocket) -> str:
    async with websocket.app.state.engine.connect() as conn:
        value = (await conn.execute(text("SELECT generation FROM instance"))).scalar_one()
    return str(value)


@router.websocket("/sync")
async def sync_endpoint(websocket: WebSocket) -> None:
    hub: SyncHub = websocket.app.state.sync_hub
    identity: IdentityService = websocket.app.state.services.identity
    principal = await identity.resolve_session(websocket.cookies.get(COOKIE, ""))
    await websocket.accept()
    if principal is None or principal.user.must_change_password:
        # Accept then close: the browser sees the code, and knows it must sign in (or, with
        # a temporary password, choose its own first: #127).
        await websocket.close(CLOSE_UNAUTHORIZED)
        return
    current = await _generation(websocket)
    if websocket.query_params.get("generation") != current:
        # Before any frame: nothing from an earlier timeline is applied.
        await websocket.close(CLOSE_GENERATION, reason=current)
        return
    peer = WebSocketPeer(websocket, principal=principal)
    hub.connect(peer)
    writer = asyncio.create_task(peer.run_writer())
    close_code: int | None = None
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            data = message.get("bytes")
            if data is None:
                close_code = CLOSE_UNSUPPORTED
                break
            try:
                await hub.handle(peer, decode_frame(data))
            except ProtocolError as exc:
                logger.warning("sync: frame rejected (%s)", exc)
                close_code = CLOSE_PROTOCOL_ERROR
                break
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(peer)
        writer.cancel()
        if close_code is not None:
            with contextlib.suppress(RuntimeError):  # already closed
                await websocket.close(close_code)
