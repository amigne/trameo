"""Sync rooms: a Yjs document loaded in memory and the subscribed connections.

The hub knows neither HTTP nor users: the API layer gives it `Peer`s (a connection)
and an authorization function.

A refusal does not close the connection, which carries other documents: the client gets
an `AUTH` message for this document. A "pending" authorization (a page created offline,
that the workspace's tree does not hold yet on the server) is evaluated again after each
projection of a tree its account can read, until it becomes a grant or a refusal, or
until `PENDING_TTL` has passed: it is then refused, and the client asks again when it
reconnects.
"""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from uuid import UUID

from pycrdt import Doc

from trameo.core.actor import Acting
from trameo.sync.protocol import (
    AwarenessEntry,
    AwarenessFrame,
    Frame,
    ProtocolError,
    SyncFrame,
    SyncStep,
    decode_awareness,
    encode_awareness,
    encode_awareness_update,
    encode_denied,
    encode_sync,
)
from trameo.sync.store import DocStore
from trameo.sync.touched import tracking

logger = logging.getLogger(__name__)

EMPTY_UPDATE = b"\x00\x00"
SNAPSHOT_EVERY = 200
# Pending subscriptions per connection beyond which the client is deemed at fault.
MAX_PENDING = 256
# Pending subscriptions of one account, all its connections together (#463): each one is
# decided again whenever a tree is projected.
MAX_PENDING_PER_ACCOUNT = 256
# All pending subscriptions of the instance (#542): beyond, a new one is refused.
MAX_PENDING_TOTAL = 4096
# Seconds a subscription may stay pending (#542): its tree is projected within seconds.
PENDING_TTL = 600.0

# Awareness frames a connection may send, all documents together (#206): a burst, then a
# steady rate per second. Beyond it, frames are dropped instead of relayed; a client's own
# presence changes far less often.
AWARENESS_BURST = 120
AWARENESS_PER_SECOND = 30.0
# Presence clients kept per connection and page: one per tab of the browser.
MAX_AWARENESS_CLIENTS = 8

Action = Literal["read", "write"]
Decision = Literal["allow", "deny", "pending"]
Authorize = Callable[[object, str, Action], Awaitable[Decision]]
# Called (without waiting) after each applied update, for the projections. The third
# argument is the principal of the writer, or the one given for a server update (None: the
# server itself).
OnChange = Callable[[str, Doc[Any], object | None], None]
# Checks the content of an update a connection may write, before it is applied (comments,
# ADR 0031): (principal, document id, document as it is, update) -> accepted. The document
# must be left untouched.
Check = Callable[[object, str, Doc[Any], bytes], Awaitable[bool]]
# The account behind a principal, recorded with its updates (page history, #87); None: an
# unknown writer or the server itself.
AuthorOf = Callable[[object | None], UUID | None]


class Peer(Protocol):
    """A client connection. `send` does not block: the frame is queued."""

    principal: object

    def send(self, data: bytes) -> None: ...

    def close(self) -> None:
        """Closes the connection (rights changed): the client reconnects and is authorized again."""


class TokenBucket:
    """`burst` tokens, refilled at `rate` per second: `take` is False once empty."""

    def __init__(self, burst: int, rate: float) -> None:
        self.burst = burst
        self.rate = rate
        self.tokens = float(burst)
        self.updated = time.monotonic()

    def take(self) -> bool:
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.updated) * self.rate)
        self.updated = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


@dataclass(eq=False)
class Room:
    doc_id: str
    doc: Doc[Any]
    last_update_id: int
    updates_since_snapshot: int
    peers: set[Peer] = field(default_factory=set)
    # Connections already told that they cannot write this document.
    read_only: set[Peer] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Last presence state of each client, by connection (#88): sent to whoever joins,
    # removed for the others when the connection goes.
    awareness: dict[Peer, dict[int, AwarenessEntry]] = field(default_factory=dict)
    # Server writes and subscriptions in progress (#548): the room is freed only once it
    # has neither those nor peers.
    users: int = 0


class SyncHub:
    def __init__(
        self,
        store: DocStore,
        authorize: Authorize,
        on_change: OnChange | None = None,
        check: Check | None = None,
        author_of: AuthorOf | None = None,
        item_map: str | None = None,
    ) -> None:
        self._store = store
        self._authorize = authorize
        self._on_change = on_change
        self._check = check
        self._author_of = author_of
        # Name of the map whose entries an update touches is recorded with it (#87).
        self._item_map = item_map
        self._rooms: dict[str, Room] = {}
        self._loading: dict[str, asyncio.Task[Room]] = {}
        # Callers waiting for a room being loaded, by document.
        self._wanted: dict[str, int] = {}
        self._peers: set[Peer] = set()
        # Pending subscriptions: connection -> document -> (the client's state vector,
        # deadline on the monotonic clock).
        self._pending: dict[Peer, dict[str, tuple[bytes, float]]] = {}
        self._awareness: dict[Peer, TokenBucket] = {}
        self.awareness_dropped = 0
        self._retrying = False
        # Accounts whose pending subscriptions the next pass decides again; None: all.
        self._retry_accounts: set[UUID] | None = set()

    @property
    def open_rooms(self) -> int:
        return len(self._rooms)

    async def _acquire(self, doc_id: str) -> Room:
        """The room of a document, loaded if needed, held until `_release` (#548): one room
        per document at a time, kept while anyone uses it."""
        self._wanted[doc_id] = self._wanted.get(doc_id, 0) + 1
        try:
            room = self._rooms.get(doc_id)
            if room is None:
                task = self._loading.get(doc_id)
                if task is None:
                    task = asyncio.create_task(self._load(doc_id))
                    self._loading[doc_id] = task
                # A caller that gives up does not cancel the load of the others.
                room = await asyncio.shield(task)
            room.users += 1
            return room
        finally:
            left = self._wanted[doc_id] - 1
            if left:
                self._wanted[doc_id] = left
            else:
                del self._wanted[doc_id]
            # A caller cancelled, or a failed load: the room is freed if nobody uses it.
            loaded = self._rooms.get(doc_id)
            if loaded is not None:
                self._free_if_unused(loaded)

    def _release(self, room: Room) -> None:
        room.users -= 1
        self._free_if_unused(room)

    def _free_if_unused(self, room: Room) -> None:
        if (
            not room.peers
            and room.users == 0
            and not self._wanted.get(room.doc_id)
            and self._rooms.get(room.doc_id) is room
        ):
            del self._rooms[room.doc_id]

    async def _load(self, doc_id: str) -> Room:
        try:
            loaded = await self._store.load(doc_id)
            room = Room(doc_id, loaded.doc, loaded.last_update_id, loaded.updates_since_snapshot)
            # Kept only if someone still waits for it.
            if self._wanted.get(doc_id):
                self._rooms[doc_id] = room
            return room
        finally:
            self._loading.pop(doc_id, None)

    def loaded_doc(self, doc_id: str) -> Doc[Any] | None:
        """The document if it is in memory (a client is subscribed to it), without loading it."""
        room = self._rooms.get(doc_id)
        return room.doc if room is not None else None

    def connect(self, peer: Peer) -> None:
        self._peers.add(peer)

    def connections(self, predicate: Callable[[object], bool]) -> int:
        """How many connections have a principal that matches."""
        return sum(1 for peer in self._peers if predicate(peer.principal))

    def _expire(self) -> None:
        """Refuses the pending subscriptions past their deadline."""
        now = time.monotonic()
        for peer, waiting in list(self._pending.items()):
            for doc_id, (_, deadline) in list(waiting.items()):
                if deadline <= now:
                    del waiting[doc_id]
                    peer.send(encode_denied(doc_id, "read"))
            if not waiting:
                del self._pending[peer]

    def _pending_total(self) -> int:
        return sum(len(waiting) for waiting in self._pending.values())

    def _pending_of_account(self, peer: Peer) -> int:
        account = self._author_of(peer.principal) if self._author_of is not None else None
        if account is None or self._author_of is None:
            return len(self._pending.get(peer, {}))
        return sum(
            len(waiting)
            for other, waiting in self._pending.items()
            if self._author_of(other.principal) == account
        )

    def revoke(self, predicate: Callable[[object], bool]) -> int:
        """Closes the connections whose principal matches (sign-out, rights removed)."""
        closed = 0
        for peer in list(self._peers):
            if predicate(peer.principal):
                peer.close()
                closed += 1
        return closed

    async def handle(self, peer: Peer, frame: Frame) -> None:
        match frame:
            case SyncFrame(step=SyncStep.STEP1):
                await self._on_step1(peer, frame)
            case SyncFrame():
                await self._on_update(peer, frame)
            case AwarenessFrame():
                await self._on_awareness(peer, frame)

    async def _on_step1(self, peer: Peer, frame: SyncFrame) -> None:
        """Subscription: send the client what it lacks, then our own state vector."""
        pending = self._pending.get(peer)
        if pending is not None:
            pending.pop(frame.doc_id, None)
        match await self._authorize(peer.principal, frame.doc_id, "read"):
            case "allow":
                await self._join(peer, frame.doc_id, frame.payload)
            case "deny":
                peer.send(encode_denied(frame.doc_id, "read"))
            case "pending":
                if self._pending_total() >= MAX_PENDING_TOTAL:
                    self._expire()
                waiting = self._pending.get(peer, {})
                if (
                    len(waiting) >= MAX_PENDING
                    or self._pending_of_account(peer) >= MAX_PENDING_PER_ACCOUNT
                ):
                    raise ProtocolError("too many pending subscriptions")
                # Checked now, not when a later pass joins the room (#542).
                _check_state_vector(frame.payload)
                if self._pending_total() >= MAX_PENDING_TOTAL:
                    # Other accounts' doing: refused, the connection is kept.
                    peer.send(encode_denied(frame.doc_id, "read"))
                    return
                self._pending.setdefault(peer, {})[frame.doc_id] = (
                    frame.payload,
                    time.monotonic() + PENDING_TTL,
                )

    async def _join(self, peer: Peer, doc_id: str, state_vector: bytes) -> None:
        room = await self._acquire(doc_id)
        try:
            async with room.lock:
                # Gone while the room was loading (a pending subscription retried, #548).
                if peer not in self._peers:
                    return
                self._subscribe(peer, room, state_vector)
        finally:
            self._release(room)

    def _subscribe(self, peer: Peer, room: Room, state_vector: bytes) -> None:
        try:
            missing = room.doc.get_update(state_vector)
        except ValueError as exc:
            raise ProtocolError("invalid state vector") from exc
        room.peers.add(peer)
        peer.send(encode_sync(room.doc_id, SyncStep.STEP2, missing))
        peer.send(encode_sync(room.doc_id, SyncStep.STEP1, room.doc.get_state()))
        present = [
            entry
            for other, entries in room.awareness.items()
            if other is not peer
            for entry in entries.values()
        ]
        if present:
            peer.send(encode_awareness(room.doc_id, encode_awareness_update(present)))

    async def _on_update(self, peer: Peer, frame: SyncFrame) -> None:
        room = self._rooms.get(frame.doc_id)
        if room is None or peer not in room.peers:
            if frame.doc_id in self._pending.get(peer, {}):
                # The client will send everything again on subscribing (answer to our step 1).
                return
            raise ProtocolError("update on a document not subscribed to")
        if frame.payload == EMPTY_UPDATE:
            return
        if await self._authorize(peer.principal, frame.doc_id, "write") != "allow" or not (
            await self._apply(peer, room, frame.payload)
        ):
            if peer not in room.read_only:
                room.read_only.add(peer)
                peer.send(encode_denied(frame.doc_id, "write"))
            return

    async def apply_server_update(
        self, doc_id: str, payload: bytes, principal: object | None = None
    ) -> None:
        """Update written by the server (import): applied, stored, broadcast to all the
        subscribed connections, and passed to the projections like the others.

        The document is loaded if it is not, then freed if nobody is subscribed to it.
        `principal` is the account the server writes for (an import), passed to `on_change`.
        """
        room = await self._acquire(doc_id)
        try:
            await self._apply(None, room, payload, principal)
        finally:
            self._release(room)

    async def _apply(
        self, peer: Peer | None, room: Room, payload: bytes, principal: object | None = None
    ) -> bool:
        """Applies, stores and broadcasts an update. False if a connection's update is
        refused by the content check (nothing is applied)."""
        if peer is not None:
            principal = peer.principal
        frame = SyncFrame(room.doc_id, SyncStep.UPDATE, payload)
        async with room.lock:
            if (
                peer is not None
                and self._check is not None
                and not await self._check(peer.principal, room.doc_id, room.doc, payload)
            ):
                logger.warning("sync: update of %s refused by the content check", room.doc_id)
                return False
            try:
                with tracking(room.doc, self._item_map) as tracked:
                    room.doc.apply_update(frame.payload)
            except ValueError as exc:
                raise ProtocolError("invalid Yjs update") from exc
            author = self._author_of(principal) if self._author_of is not None else None
            acting = principal if isinstance(principal, Acting) else None
            room.last_update_id = await self._store.append(
                room.doc_id,
                frame.payload,
                author,
                tracked.record(),
                acting.automation_id if acting else None,
                acting.run_id if acting else None,
                tracked.changes(),
            )
            room.updates_since_snapshot += 1
            message = encode_sync(room.doc_id, SyncStep.UPDATE, frame.payload)
            for other in room.peers:
                if other is not peer:
                    other.send(message)
            if self._on_change is not None:
                try:
                    self._on_change(room.doc_id, room.doc, principal)
                except Exception:
                    logger.exception("sync: change callback failed for %s", room.doc_id)
            if room.updates_since_snapshot >= SNAPSHOT_EVERY:
                await self._store.snapshot(room.doc_id, room.last_update_id, room.doc.get_update())
                room.updates_since_snapshot = 0
        return True

    async def retry_pending(self, accounts: Iterable[UUID] | None = None) -> None:
        """Evaluates the pending subscriptions again, once a tree was projected: only a tree
        change gives a page its workspace. Never after each update (#463): that cost every
        writer the decisions of every pending subscription of every connection.

        `accounts`: the members of the projected workspace, whose subscriptions alone it
        may decide (#542); None: every account. Expired subscriptions are refused, whoever
        they belong to. Calls made while it runs are folded into one more pass."""
        if self._retry_accounts is not None:
            if accounts is None:
                self._retry_accounts = None
            else:
                self._retry_accounts.update(accounts)
        if self._retrying:
            return
        self._retrying = True
        try:
            while self._retry_accounts is None or self._retry_accounts:
                wanted, self._retry_accounts = self._retry_accounts, set()
                await self._retry_pending_once(wanted)
        finally:
            self._retrying = False

    async def _retry_pending_once(self, accounts: set[UUID] | None) -> None:
        self._expire()
        for peer, waiting in list(self._pending.items()):
            if not (
                accounts is None
                or self._author_of is None
                or self._author_of(peer.principal) in accounts
            ):
                continue
            for doc_id, entry in list(waiting.items()):
                if peer in self._peers and waiting.get(doc_id) is entry:
                    await self._retry_one(peer, waiting, doc_id, entry)
            if not waiting and self._pending.get(peer) is waiting:
                self._pending.pop(peer, None)

    async def _retry_one(
        self,
        peer: Peer,
        waiting: dict[str, tuple[bytes, float]],
        doc_id: str,
        entry: tuple[bytes, float],
    ) -> None:
        """One pending subscription: its failure is its own, not the pass's (#542)."""
        try:
            decision = await self._authorize(peer.principal, doc_id, "read")
            if decision == "pending" or waiting.get(doc_id) is not entry:
                return
            waiting.pop(doc_id, None)
            if decision == "allow":
                await self._join(peer, doc_id, entry[0])
            else:
                peer.send(encode_denied(doc_id, "read"))
        except Exception:
            logger.exception("sync: pending subscription to %s failed", doc_id)
            if waiting.get(doc_id) is entry:
                waiting.pop(doc_id, None)
            peer.send(encode_denied(doc_id, "read"))

    async def _on_awareness(self, peer: Peer, frame: AwarenessFrame) -> None:
        room = self._rooms.get(frame.doc_id)
        if room is None or peer not in room.peers:
            return
        bucket = self._awareness.get(peer)
        if bucket is None:
            bucket = self._awareness[peer] = TokenBucket(AWARENESS_BURST, AWARENESS_PER_SECOND)
        if not bucket.take():
            self.awareness_dropped += 1
            return
        entries = decode_awareness(frame.payload)
        owned = room.awareness.setdefault(peer, {})
        taken = {c for other, own in room.awareness.items() if other is not peer for c in own}
        kept: list[AwarenessEntry] = []
        for entry in entries:
            # A client id of another connection, or more clients than a connection has tabs.
            if entry.client in taken or (
                entry.client not in owned and len(owned) >= MAX_AWARENESS_CLIENTS
            ):
                continue
            stamped = AwarenessEntry(entry.client, entry.clock, self._stamp(peer, entry.state))
            if stamped.state == "null":
                owned.pop(entry.client, None)
            else:
                owned[entry.client] = stamped
            kept.append(stamped)
        if not owned:
            room.awareness.pop(peer, None)
        if kept:
            self._broadcast_awareness(room, peer, kept)

    def _stamp(self, peer: Peer, state: str) -> str:
        """The state, its `user` replaced by the account of the connection: a client
        cannot show itself under another member's name (#88)."""
        if state == "null":
            return state
        try:
            value = json.loads(state)
        except ValueError as exc:
            raise ProtocolError("invalid awareness state") from exc
        if not isinstance(value, dict) or "user" not in value:
            return state
        author = self._author_of(peer.principal) if self._author_of else None
        if author is None:
            del value["user"]
        else:
            value["user"] = {"id": str(author)}
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _broadcast_awareness(room: Room, peer: Peer, entries: list[AwarenessEntry]) -> None:
        message = encode_awareness(room.doc_id, encode_awareness_update(entries))
        for other in room.peers:
            if other is not peer:
                other.send(message)

    async def disconnect(self, peer: Peer) -> None:
        """Unsubscribes the connection everywhere and frees the documents nobody follows."""
        self._peers.discard(peer)
        self._pending.pop(peer, None)
        self._awareness.pop(peer, None)
        for room in list(self._rooms.values()):
            if peer not in room.peers:
                continue
            async with room.lock:
                room.peers.discard(peer)
                room.read_only.discard(peer)
                gone = room.awareness.pop(peer, None)
                if gone and room.peers:
                    self._broadcast_awareness(
                        room,
                        peer,
                        [AwarenessEntry(e.client, e.clock + 1, "null") for e in gone.values()],
                    )
                self._free_if_unused(room)


def _check_state_vector(state_vector: bytes) -> None:
    """A state vector the client can be answered from, read against an empty document."""
    try:
        Doc().get_update(state_vector)
    except ValueError as exc:
        raise ProtocolError("invalid state vector") from exc
