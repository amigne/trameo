"""Point d'entrée WebSocket `/sync` : une connexion par client, plusieurs documents multiplexés."""

import asyncio
import contextlib
import logging
from typing import Final

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from trameo.sync import PermissionDenied, ProtocolError, SyncHub, decode_frame

logger = logging.getLogger(__name__)
router = APIRouter()

# Codes de fermeture (plage 4000-4999 réservée aux applications)
CLOSE_PROTOCOL_ERROR: Final = 1002
CLOSE_UNSUPPORTED: Final = 1003
CLOSE_TOO_SLOW: Final = 4008
CLOSE_FORBIDDEN: Final = 4403

# Trames en attente d'envoi au-delà desquelles on juge le client trop lent.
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
            # Perdre une trame casserait la convergence : on ferme, le client se resynchronisera.
            logger.warning("synchro : client trop lent, connexion fermée")
            self._closing = asyncio.create_task(self._ws.close(CLOSE_TOO_SLOW))

    async def run_writer(self) -> None:
        while True:
            data = await self._queue.get()
            await self._ws.send_bytes(data)


@router.websocket("/sync")
async def sync_endpoint(websocket: WebSocket) -> None:
    hub: SyncHub = websocket.app.state.sync_hub
    await websocket.accept()
    peer = WebSocketPeer(websocket, principal=None)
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
                logger.warning("synchro : trame rejetée (%s)", exc)
                close_code = CLOSE_PROTOCOL_ERROR
                break
            except PermissionDenied as exc:
                logger.info("synchro : %s", exc)
                close_code = CLOSE_FORBIDDEN
                break
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(peer)
        writer.cancel()
        if close_code is not None:
            with contextlib.suppress(RuntimeError):  # déjà fermée
                await websocket.close(close_code)
