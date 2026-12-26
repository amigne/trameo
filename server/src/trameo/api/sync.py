"""WebSocket entry point `/sync`: one connection per client, several multiplexed documents."""

import asyncio
import contextlib
import logging
from collections.abc import MutableMapping
from typing import Any, Final, Protocol

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import text

from trameo.api.security import COOKIE
from trameo.core.token_scope import set_token_scope
from trameo.identity import SessionUser
from trameo.identity.tokens import TokenService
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
# Too many sync connections for the account (#463): the client tries again later.
CLOSE_TRY_LATER: Final = 1013
# Sync connections an account may hold, all devices and tabs together.
MAX_CONNECTIONS_PER_ACCOUNT = 32

# Frames waiting to be sent beyond which the client is deemed too slow.
MAX_PENDING_FRAMES: Final = 1024
# The same in bytes, whatever the size of the last frame.
MAX_PENDING_BYTES: Final = 64 * 1024 * 1024
# Bytes waiting to be sent from which the next frames of the client wait: what it asks for
# must not pile up faster than it takes it.
PAUSE_READING_BYTES: Final = 4 * 1024 * 1024
# Frames, and their bytes, read in advance from a client meanwhile.
MAX_READ_FRAMES: Final = 1024
MAX_READ_BYTES: Final = 16 * 1024 * 1024
# How often an open connection checks that its session is still valid (#209): expired
# (idle or absolute lifetime), closed elsewhere, or the account disabled.
SESSION_CHECK_SECONDS = 300.0
# Session checks that may fail in a row (database unreachable...) before the connection is
# closed: the client reconnects and is authorized again (#237).
MAX_FAILED_SESSION_CHECKS: Final = 3


class WebSocketPeer:
    def __init__(self, websocket: WebSocket, principal: object) -> None:
        self.principal = principal
        self._ws = websocket
        self._queue: asyncio.Queue[bytes] = asyncio.Queue(MAX_PENDING_FRAMES)
        self._waiting = 0
        self._drained = asyncio.Event()
        self._drained.set()
        self._gone = False
        self._closing: asyncio.Task[None] | None = None
        # A frame came from the client since the last session check: activity.
        self.active = False

    def send(self, data: bytes) -> None:
        if self._closing is not None or self._gone:
            return
        if self._queue.full() or self._waiting > MAX_PENDING_BYTES:
            # Losing a frame would break convergence: close, the client will sync again.
            logger.warning("sync: client too slow, connection closed")
            self._close(CLOSE_TOO_SLOW)
            return
        self._queue.put_nowait(data)
        self._waiting += len(data)
        if self._waiting > PAUSE_READING_BYTES:
            self._drained.clear()

    def gone(self) -> None:
        """The client left: nothing more is sent, nor waited for."""
        self._gone = True
        self._drained.set()

    async def drained(self) -> None:
        """Returns once little is left to send, or the connection closes."""
        await self._drained.wait()

    @property
    def closing(self) -> bool:
        return self._closing is not None

    @property
    def left(self) -> bool:
        return self.closing or self._gone

    def close(self) -> None:
        self._close(CLOSE_RIGHTS_CHANGED)

    def close_unauthorized(self) -> None:
        """The session is over: the client stops reconnecting and asks to sign in."""
        self._close(CLOSE_UNAUTHORIZED)

    def _close(self, code: int) -> None:
        if self._closing is None:
            self._drained.set()
            self._closing = asyncio.create_task(self._safe_close(code))

    async def _safe_close(self, code: int) -> None:
        with contextlib.suppress(RuntimeError):
            await self._ws.close(code)

    async def run_writer(self) -> None:
        try:
            while True:
                data = await self._queue.get()
                await self._ws.send_bytes(data)
                self._waiting -= len(data)
                if self._waiting <= PAUSE_READING_BYTES:
                    self._drained.set()
        finally:
            self.gone()


def _size(message: MutableMapping[str, Any]) -> int:
    """What a message received takes, text frames included: they are refused when their
    turn comes, and wait in memory until then."""
    return len(message.get("bytes") or b"") + len(message.get("text") or "")


class Inbox:
    """What the client sent, read while the server still answers what came before: the
    connection notices the client leaving and stays alive, however long the answers take."""

    def __init__(self, websocket: WebSocket, peer: WebSocketPeer) -> None:
        self._ws = websocket
        self._peer = peer
        self._messages: asyncio.Queue[MutableMapping[str, Any]] = asyncio.Queue(MAX_READ_FRAMES)
        self._bytes = 0
        self._room = asyncio.Event()
        self._room.set()

    async def run(self) -> None:
        message: MutableMapping[str, Any] = {"type": "websocket.disconnect"}
        try:
            while True:
                await self._room.wait()
                message = await self._ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                self._bytes += _size(message)
                if self._bytes > MAX_READ_BYTES:
                    self._room.clear()
                await self._messages.put(message)
        except RuntimeError, WebSocketDisconnect:  # already closed
            message = {"type": "websocket.disconnect"}
        finally:
            # Whatever ended the reading, the connection is told: it would wait for ever.
            self._peer.gone()
            await self._messages.put(message)

    async def next(self) -> MutableMapping[str, Any]:
        """The next message, once little is left to send to the client."""
        message = await self._messages.get()
        await self._peer.drained()
        self._bytes -= _size(message)
        if self._bytes <= MAX_READ_BYTES:
            self._room.set()
        return message


async def _generation(websocket: WebSocket) -> str:
    async with websocket.app.state.engine.connect() as conn:
        value = (await conn.execute(text("SELECT generation FROM instance"))).scalar_one()
    return str(value)


class SessionChecker(Protocol):
    async def resolve_session(self, token: str, *, touch: bool = True) -> SessionUser | None: ...


class TokenChecker:
    """Checks a connection opened with a sync ticket against its token (ADR 0041): `token`
    is then the hexadecimal digest of the personal access token."""

    def __init__(self, tokens: TokenService) -> None:
        self._tokens = tokens

    async def resolve_session(self, token: str, *, touch: bool = True) -> SessionUser | None:
        try:
            digest = bytes.fromhex(token)
        except ValueError:
            return None
        user = await self._tokens.resolve_digest(digest)
        # A connected application's token syncs nothing (#696).
        if user is not None and user.token is not None and user.token.connector:
            return None
        return user


async def watch_session(identity: SessionChecker, token: str, peer: WebSocketPeer) -> None:
    """Closes the connection once its session is no longer valid (#209). Frames sent by
    the client count as activity, like requests do."""
    failures = 0
    while True:
        await asyncio.sleep(SESSION_CHECK_SECONDS)
        active, peer.active = peer.active, False
        try:
            principal = await identity.resolve_session(token, touch=active)
        except Exception:
            # Never end silently (#237): the connection would stay open without checks.
            failures += 1
            peer.active = peer.active or active  # this activity is reported next time
            if failures >= MAX_FAILED_SESSION_CHECKS:
                logger.exception("sync: session check failed %d times, connection closed", failures)
                peer.close()
                return
            logger.exception("sync: session check failed, retrying at the next interval")
            continue
        failures = 0
        if principal is None:
            peer.close_unauthorized()
            return


async def answer(hub: SyncHub, peer: WebSocketPeer, inbox: Inbox) -> int | None:
    """Handles what a client sends, until it leaves; the code to close the connection with
    when it is at fault."""
    while True:
        message = await inbox.next()
        # What was received before the connection was closed is not read after it: its
        # session may be over. A client still allowed sends it again on reconnecting.
        if peer.closing or message["type"] == "websocket.disconnect":
            return None
        data = message.get("bytes")
        if data is None:
            return CLOSE_UNSUPPORTED
        peer.active = True
        try:
            await hub.handle(peer, decode_frame(data))
        except ProtocolError as exc:
            logger.warning("sync: frame rejected (%s)", exc)
            return CLOSE_PROTOCOL_ERROR


@router.websocket("/sync")
async def sync_endpoint(websocket: WebSocket) -> None:
    hub: SyncHub = websocket.app.state.sync_hub
    services = websocket.app.state.services
    ticket = websocket.query_params.get("ticket")
    checker: SessionChecker
    if ticket is not None:
        # A native client (ADR 0041): the ticket stands for a personal access token, whose
        # limits apply to the whole connection.
        digest = services.sync_tickets.consume(ticket)
        checker = TokenChecker(services.tokens)
        token = digest.hex() if digest is not None else ""
    else:
        checker = services.identity
        token = websocket.cookies.get(COOKIE, "")
    principal = await checker.resolve_session(token) if token else None
    set_token_scope(principal.token if principal is not None else None)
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
    account = principal.user.id
    if (
        hub.connections(lambda p: isinstance(p, SessionUser) and p.user.id == account)
        >= MAX_CONNECTIONS_PER_ACCOUNT
    ):
        await websocket.close(CLOSE_TRY_LATER, reason="too many connections")
        return
    peer = WebSocketPeer(websocket, principal=principal)
    hub.connect(peer)
    inbox = Inbox(websocket, peer)
    reader = asyncio.create_task(inbox.run())
    writer = asyncio.create_task(peer.run_writer())
    watcher = asyncio.create_task(watch_session(checker, token, peer))
    close_code: int | None = None
    try:
        # Ended while the connection was opening: whoever closes connections did not see it.
        if await checker.resolve_session(token, touch=False) is None:
            close_code = CLOSE_UNAUTHORIZED
        else:
            close_code = await answer(hub, peer, inbox)
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(peer)
        reader.cancel()
        writer.cancel()
        watcher.cancel()
        if close_code is not None:
            with contextlib.suppress(RuntimeError):  # already closed
                await websocket.close(close_code)
