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
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal, Protocol
from uuid import UUID

from pycrdt import Doc, Map

from trameo.core.actor import Acting
from trameo.core.pairs import Pairs, admit, halve
from trameo.core.trial import FREE_STEPS, affordable, steps_of
from trameo.core.update_shape import (
    Shape,
    UpdateIncomplete,
    UpdateMalformed,
    UpdateRefused,
    deleted_in,
    shape_of,
)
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
from trameo.sync.touched import prune, tracking

logger = logging.getLogger(__name__)

EMPTY_UPDATE = b"\x00\x00"
SNAPSHOT_EVERY = 200
# Size from which an update is looked at in a thread.
_LARGE_UPDATE = 64 * 1024
# Seconds a document takes to load from which it is deemed long to read.
_SLOW_LOAD = 1.0
# Ranges deleted by an update from which those the document has deleted are told apart.
_FEW_CUTS = 16
# Pending subscriptions per connection beyond which the client is deemed at fault.
MAX_PENDING = 256
# Pending subscriptions of one account, all its connections together (#463): each one is
# decided again whenever a tree is projected.
MAX_PENDING_PER_ACCOUNT = 256
# All pending subscriptions of the instance (#542): beyond, a new one is refused.
MAX_PENDING_TOTAL = 4096
# State vectors kept with the pending subscriptions, in bytes at most each.
_MAX_KEPT_VECTOR = 16 * 1024
_EMPTY_VECTOR = b"\x00"
# Seconds a subscription may stay pending (#542): its tree is projected within seconds.
PENDING_TTL = 600.0

# Awareness frames a connection may send, all documents together (#206): a burst, then a
# steady rate per second. Beyond it, frames are dropped instead of relayed; a client's own
# presence changes far less often.
AWARENESS_BURST = 120
AWARENESS_PER_SECOND = 30.0
# Updates that need all of the document read, those that wait for others or cut a character
# in two, an account may send: a burst, then a steady rate per second. An editor hardly
# ever sends one.
COSTLY_BURST = 20
COSTLY_PER_SECOND = 1.0
# The most an account may owe, in seconds.
MAX_WAIT = 60.0
# The size of a document that counts as one more.
_COSTLY_SIZE = 256 * 1024
# Presence clients kept per connection and page: one per tab of the browser.
MAX_AWARENESS_CLIENTS = 8

Action = Literal["read", "write"]
Decision = Literal["allow", "deny", "pending"]
Authorize = Callable[[object, str, Action], Awaitable[Decision]]
# Called (without waiting) after each applied update, for the projections. The third
# argument is the principal of the writer, or the one given for a server update (None: the
# server itself), the last one the update.
OnChange = Callable[[str, Doc[Any], object | None, bytes], None]
# Checks the content of an update a connection may write, before it is applied (comments,
# ADR 0031): (principal, document id, document as it is, update) -> the update to apply, None
# to refuse it. The document must be left untouched.
Check = Callable[[object, str, Doc[Any], bytes], Awaitable[bytes | None]]
# What is held in memory of a stored document: (document id, document) -> document.
Prepare = Callable[[str, Doc[Any]], Doc[Any]]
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

    def owe(self, cost: float) -> float:
        """Takes `cost` tokens, in advance if they are missing: how long to wait for them,
        after those already waited for."""
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.updated) * self.rate) - cost
        self.tokens = max(self.tokens, -MAX_WAIT * self.rate)
        self.updated = now
        return max(0.0, -self.tokens / self.rate)


@dataclass(eq=False)
class Room:
    doc_id: str
    doc: Doc[Any]
    last_update_id: int
    updates_since_snapshot: int
    peers: set[Peer] = field(default_factory=set)
    # Connections already told that they cannot write this document.
    read_only: set[Peer] = field(default_factory=set)
    # Connections asked again for their document, one of their updates waiting for others.
    asked: set[Peer] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Last presence state of each client, by connection (#88): sent to whoever joins,
    # removed for the others when the connection goes.
    awareness: dict[Peer, dict[int, AwarenessEntry]] = field(default_factory=dict)
    # Server writes and subscriptions in progress (#548): the room is freed only once it
    # has neither those nor peers.
    users: int = 0
    # Its characters of two units (`core/pairs.py`); None: to be read from the document.
    pairs: Pairs | None = None
    # It holds a change that could not be stored (#861): nobody uses it any more.
    abandoned: bool = False
    # Its size as an update and its items, or more; None: not counted yet.
    size: int | None = None
    items: int | None = None
    # The bytes of its values that may be kept as one item, counted with them.
    values: int = 0
    # Steps its updates may have taken since one was tried (`core/trial.py`).
    steps: int = 0
    # It was long to load: what may be long to add is tried at once.
    slow: bool = False

    def grow(self, payload: bytes, shape: Shape) -> None:
        if self.size is not None:
            self.size += len(payload)
        if self.items is not None:
            self.items += shape.items
            self.values += shape.values


class _TooSoon(Exception):
    """A costly update of an account that still owes for others."""


def _left(peer: Peer) -> bool:
    """The connection closes or its client is gone."""
    return getattr(peer, "left", False)


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _cost_of(doc: Doc[Any]) -> float:
    return 1 + len(doc.get_update()) / _COSTLY_SIZE


def _known_part(state: bytes, update: bytes) -> bytes | None:
    """What an update changes in a document at once, None when all of it waits for changes
    the document does not have. Given and returned as updates, to run in a thread."""
    doc: Doc[Any] = Doc()
    doc.apply_update(state)
    before = doc.get_state()
    unchanged = doc.get_update(before)
    doc, _, update = admit(doc, Pairs(state), update)
    doc.apply_update(update)
    known = doc.get_update(before)
    return known if known != unchanged else None


class DocumentRemoved(Exception):
    """The server writes in a document whose item was removed for good meanwhile."""


class Held:
    """Documents nobody else writes in meanwhile (`SyncHub.holding`)."""

    def __init__(self, hub: SyncHub, rooms: Mapping[str, Room]) -> None:
        self._hub = hub
        self._rooms = rooms

    async def apply(self, doc_id: str, payload: bytes, principal: object | None = None) -> None:
        await self._hub._apply_held(None, self._rooms[doc_id], payload, principal)

    def retire(self, doc_ids: Iterable[str]) -> None:
        """Devices that still have these documents open are told they cannot write there."""
        self._hub._retired.update(doc_id for doc_id in doc_ids if doc_id in self._rooms)


class SyncHub:
    def __init__(
        self,
        store: DocStore,
        authorize: Authorize,
        on_change: OnChange | None = None,
        check: Check | None = None,
        author_of: AuthorOf | None = None,
        item_map: str | None = None,
        prepare: Prepare | None = None,
        roots: Mapping[str, Any] | None = None,
    ) -> None:
        self._store = store
        self._prepare = prepare
        self._authorize = authorize
        self._on_change = on_change
        self._check = check
        self._author_of = author_of
        # Name of the map whose entries an update touches is recorded with it (#87).
        self._item_map = item_map
        # The top-level types of the documents, by name: an update may not write in others.
        self._roots = roots
        self._rooms: dict[str, Room] = {}
        # Documents whose item is gone for good: nobody writes in them any more, whether or
        # not someone still has them open. Their ids are never used again.
        self._retired: set[str] = set()
        self._loading: dict[str, asyncio.Task[Room]] = {}
        # Callers waiting for a room being loaded, by document.
        self._wanted: dict[str, int] = {}
        self._peers: set[Peer] = set()
        # Pending subscriptions: connection -> document -> (the client's state vector,
        # deadline on the monotonic clock).
        self._pending: dict[Peer, dict[str, tuple[bytes, float]]] = {}
        self._awareness: dict[Peer, TokenBucket] = {}
        # How many updates that need all of the document read each account may ask.
        self._cost_buckets: dict[object, TokenBucket] = {}
        # Connections whose update in progress may cost, and accounts one of whose updates had
        # to wait for its turn.
        self._admitted: set[Peer] = set()
        self._turns: set[object] = set()
        self._retrying = False
        # Accounts whose pending subscriptions the next pass decides again; None: all.
        self._retry_accounts: set[UUID] | None = set()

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

    @contextlib.asynccontextmanager
    async def _locked(self, doc_id: str) -> AsyncIterator[Room]:
        """The room of a document, its lock held: loaded again if the one waited for was
        abandoned meanwhile."""
        while True:
            room = await self._acquire(doc_id)
            try:
                async with room.lock:
                    if not room.abandoned:
                        yield room
                        return
            finally:
                self._release(room)

    def _abandon(self, room: Room) -> None:
        """Forgets a room whose document holds a change that could not be stored (#861): the
        next one to ask loads it again. Its devices are disconnected: they send what the
        server lacks when they come back."""
        room.abandoned = True
        if self._rooms.get(room.doc_id) is room:
            del self._rooms[room.doc_id]
        for peer in list(room.peers):
            peer.close()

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
            begun = time.monotonic()
            loaded = await self._store.load(doc_id)
            slow = time.monotonic() - begun > _SLOW_LOAD
            doc, updates = loaded.doc, loaded.updates_since_snapshot
            if self._prepare is not None and (prepared := self._prepare(doc_id, doc)) is not doc:
                doc = prepared
                if updates:
                    # What was left out stays out: the next loading starts from here.
                    await self._store.snapshot(doc_id, loaded.last_update_id, doc.get_update())
                    updates = 0
            room = Room(doc_id, doc, loaded.last_update_id, updates, pairs=loaded.pairs)
            room.slow = slow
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
                    # A large one is not kept: the whole document is sent instead.
                    frame.payload if len(frame.payload) <= _MAX_KEPT_VECTOR else _EMPTY_VECTOR,
                    time.monotonic() + PENDING_TTL,
                )

    async def _join(self, peer: Peer, doc_id: str, state_vector: bytes) -> None:
        async with self._locked(doc_id) as room:
            # Gone while the room was loading (a pending subscription retried, #548).
            if peer not in self._peers:
                return
            self._subscribe(peer, room, state_vector)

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
        try:
            written = await self._write(peer, room, frame)
        except _TooSoon:
            # Nothing is lost: what the connection sends next is read later.
            account = self._cost_key(peer)
            while not _left(peer) and (account in self._turns or self._owed(peer)):
                await _pause(min(max(self._owed(peer), 0.1), 1.0))
            if _left(peer) or self._rooms.get(frame.doc_id) is not room:
                # Its session may be over: the device sends it again when it reconnects.
                return
            # One at a time for an account, however many its connections.
            self._turns.add(account)
            self._admitted.add(peer)
            try:
                written = await self._write(peer, room, frame)
            finally:
                self._turns.discard(account)
        if not written and peer not in room.read_only:
            room.read_only.add(peer)
            peer.send(encode_denied(frame.doc_id, "write"))

    async def _write(self, peer: Peer, room: Room, frame: SyncFrame) -> bool:
        try:
            return await self._authorize(peer.principal, frame.doc_id, "write") == "allow" and (
                await self._apply(peer, room, frame.payload)
            )
        finally:
            self._admitted.discard(peer)

    def _cost_key(self, peer: Peer) -> object:
        account = self._author_of(peer.principal) if self._author_of is not None else None
        return peer if account is None else account

    def _owed(self, peer: Peer) -> float:
        """How long the account has to wait for what its last updates cost."""
        bucket = self._cost_buckets.get(self._cost_key(peer))
        return 0.0 if bucket is None else bucket.owe(0)

    def _cost_bucket(self, peer: Peer) -> TokenBucket:
        """Shared by the connections of an account: a new one does not start afresh."""
        key = self._cost_key(peer)
        bucket = self._cost_buckets.get(key)
        if bucket is None:
            now = time.monotonic()
            for other, kept in list(self._cost_buckets.items()):
                # Full again: nothing is owed any more.
                if kept.tokens + (now - kept.updated) * kept.rate >= kept.burst:
                    del self._cost_buckets[other]
            bucket = TokenBucket(COSTLY_BURST, COSTLY_PER_SECOND)
            self._cost_buckets[key] = bucket
        return bucket

    async def apply_server_update(
        self,
        doc_id: str,
        payload: bytes,
        principal: object | None = None,
        *,
        item: UUID | None = None,
    ) -> None:
        """Update written by the server (import): applied, stored, broadcast to all the
        subscribed connections, and passed to the projections like the others.

        The document is loaded if it is not, then freed if nobody is subscribed to it.
        `principal` is the account the server writes for (an import), passed to `on_change`.
        `item`: the entry of the item map the update changes; `DocumentRemoved` when it is no
        longer there, as nothing would be kept.
        """
        async with self._locked(doc_id) as room:
            if (
                item is not None
                and self._item_map is not None
                and str(item) not in room.doc.get(self._item_map, type=Map)
            ):
                raise DocumentRemoved(room.doc_id)
            _, too_deep = await self._apply_held(None, room, payload, principal)
        if too_deep:
            await self._prune(doc_id, too_deep)

    async def _apply(self, peer: Peer, room: Room, payload: bytes) -> bool:
        """Applies, stores and broadcasts the update of a connection. False if it is refused
        by the content check (nothing is applied)."""
        async with room.lock:
            if room.abandoned:
                # The connection is being closed: the device sends it again.
                return True
            done, too_deep = await self._apply_held(peer, room, payload, peer.principal)
        if too_deep:
            await self._prune(room.doc_id, too_deep)
        return done

    @contextlib.asynccontextmanager
    async def holding(self, doc_ids: Iterable[str]) -> AsyncIterator[Held]:
        """Keeps these documents as they are, but for what is written with what it gives:
        the updates of others wait. Within it, `apply_server_update` is for other documents
        only. Taken in the same order by everyone: two holders never wait for each other."""
        async with contextlib.AsyncExitStack() as held:
            yield Held(
                self,
                {
                    doc_id: await held.enter_async_context(self._locked(doc_id))
                    for doc_id in sorted(set(doc_ids))
                },
            )

    async def _apply_held(
        self, peer: Peer | None, room: Room, payload: bytes, principal: object | None
    ) -> tuple[bool, set[tuple[Any, ...]]]:
        """`_apply`, the lock of the room being held; also gives what is nested too deep."""
        if room.abandoned:
            raise RuntimeError(f"{room.doc_id}: an earlier change could not be stored")
        if room.doc_id in self._retired:
            if peer is None:
                raise DocumentRemoved(room.doc_id)
            return False, set()
        looked = await self._look(room, payload, self._roots if peer is not None else None, peer)
        if looked is None:
            if peer is None:
                raise ValueError("update refused: malformed or nested too deep")
            return False, set()
        if peer is not None and looked[0] is not payload:
            if peer not in room.asked:
                # Asked once for all it has: what was missing comes with the answer.
                room.asked.add(peer)
                peer.send(encode_sync(room.doc_id, SyncStep.STEP1, room.doc.get_state()))
        elif peer is not None:
            room.asked.discard(peer)
        payload, extends = looked
        if not payload:
            logger.warning("sync: update of %s waits for changes it lacks", room.doc_id)
            return True, set()
        # Kept for the room only once the update is accepted.
        doc, pairs, payload = await self._mend(room, payload, peer)
        if peer is not None and self._check is not None:
            checked = await self._check(peer.principal, room.doc_id, doc, payload)
            if checked is None:
                logger.warning("sync: update of %s refused by the content check", room.doc_id)
                return False, set()
            payload = checked
        try:
            with tracking(doc, self._item_map, self._roots if extends else None) as tracked:
                doc.apply_update(payload)
        except ValueError as exc:
            raise ProtocolError("invalid Yjs update") from exc
        room.doc, room.pairs = doc, pairs
        author = self._author_of(principal) if self._author_of is not None else None
        acting = principal if isinstance(principal, Acting) else None
        try:
            room.last_update_id = await self._store.append(
                room.doc_id,
                payload,
                author,
                tracked.record(),
                acting.automation_id if acting else None,
                acting.run_id if acting else None,
                tracked.changes(),
            )
        except BaseException:
            # Cancelled too: whether it was stored is then unknown.
            logger.warning("sync: update of %s not stored, document closed", room.doc_id)
            self._abandon(room)
            raise
        room.updates_since_snapshot += 1
        message = encode_sync(room.doc_id, SyncStep.UPDATE, payload)
        for other in room.peers:
            if other is not peer:
                other.send(message)
        if self._on_change is not None:
            try:
                self._on_change(room.doc_id, room.doc, principal, payload)
            except Exception:
                logger.exception("sync: change callback failed for %s", room.doc_id)
        if room.updates_since_snapshot >= SNAPSHOT_EVERY:
            await self._store.snapshot(room.doc_id, room.last_update_id, room.doc.get_update())
            room.updates_since_snapshot = 0
        return True, tracked.too_deep

    async def _look(
        self,
        room: Room,
        payload: bytes,
        roots: Mapping[str, Any] | None,
        peer: Peer | None = None,
    ) -> tuple[bytes, bool] | None:
        """The update to apply and whether it goes inside what the document holds, None when
        it is refused. Changes that come before those they depend on are left out: the
        device sends them again when it reconnects; empty when nothing else is left. `roots`:
        the top-level types a device may write in."""
        state = room.doc.get_state()
        try:
            if len(payload) < _LARGE_UPDATE:
                shape = shape_of(payload, state, roots)
            else:
                shape = await asyncio.to_thread(shape_of, payload, state, roots)
            if not await self._affordable(room, payload, shape, peer):
                return None
            return payload, shape.extends
        except UpdateMalformed as exc:
            raise ProtocolError("invalid Yjs update") from exc
        except UpdateRefused as exc:
            logger.warning("sync: update of %s refused: %s", room.doc_id, exc)
            return None
        except UpdateIncomplete as exc:
            self._note_cost(peer, room.doc)
            if not await self._affordable(room, payload, exc.shape, peer):
                return None
            try:
                known = await asyncio.to_thread(_known_part, room.doc.get_update(), payload)
            except ValueError as exc:
                raise ProtocolError("invalid Yjs update") from exc
            return known or b"", True

    async def _affordable(
        self, room: Room, payload: bytes, shape: Shape, peer: Peer | None
    ) -> bool:
        """Whether an update of a device is read in a reasonable time. What the server
        writes was made here, or read before."""
        if peer is None:
            room.grow(payload, shape)
            return True
        if not shape.loose and not shape.cuts:
            return True
        if room.size is None:
            room.size = len(room.doc.get_update())
        cuts = shape.cuts
        if cuts > _FEW_CUTS:
            # A device sends all it has deleted each time it connects.
            nothing_new = room.doc.get_update(room.doc.get_state())
            known = await asyncio.to_thread(deleted_in, nothing_new)
            cuts = await asyncio.to_thread(shape.fresh, known)
        free = FREE_STEPS // 20 if room.slow else FREE_STEPS
        size = room.size + len(payload)

        def steps(items: int, values: int) -> int:
            return room.steps + steps_of(
                shape.loose, items + shape.items, cuts, size, values + shape.values
            )

        # At least three bytes each: counted for good only when that is not enough.
        if room.items is None:
            taken = steps(room.size // 3, room.size)
            if taken > free:
                whole = await asyncio.to_thread(shape_of, room.doc.get_update())
                room.items, room.values = whole.items, whole.values
        if room.items is not None:
            taken = steps(room.items, room.values)
        if taken > free:
            self._note_cost(peer, room.doc)
            parts = [room.doc.get_update(), payload]
            begun = time.monotonic()
            fine = await asyncio.to_thread(affordable, parts)
            self._cost_bucket(peer).owe(time.monotonic() - begun)
            if not fine:
                logger.warning("sync: update of %s refused: too long to read", room.doc_id)
                return False
            room.steps = 0
        else:
            room.steps = taken
        room.grow(payload, shape)
        return True

    def _note_cost(self, peer: Peer | None, doc: Doc[Any]) -> None:
        """Before the work: it counts however the update ends. While the account still owes
        for others, `_TooSoon`: only what costs waits, never ordinary changes."""
        if peer is not None:
            if peer not in self._admitted:
                if self._cost_key(peer) in self._turns or self._owed(peer):
                    raise _TooSoon
                self._admitted.add(peer)
            self._cost_bucket(peer).owe(_cost_of(doc))

    async def _mend(
        self, room: Room, payload: bytes, peer: Peer | None
    ) -> tuple[Doc[Any], Pairs, bytes]:
        """The document and the update to apply to it, where the update cuts a character in
        two: another document then. What is long is done in a thread."""

        async def away[T](size: int, work: Callable[[], T]) -> T:
            return work() if size < _LARGE_UPDATE else await asyncio.to_thread(work)

        doc = room.doc
        if room.pairs is None:
            state = doc.get_update()
            room.pairs = await away(len(state), partial(Pairs, state))
        pairs = room.pairs
        look = await away(len(payload), partial(pairs.look, payload))
        if look is None:
            return doc, pairs, payload
        if look.hit:
            self._note_cost(peer, doc)
            state = doc.get_update()
            halved = await away(len(state), partial(halve, state, look.hit))
            if halved is not state:
                doc = Doc()
                doc.apply_update(halved)
        vector = doc.get_state()
        pairs, payload = await away(len(payload), partial(pairs.settle, look, payload, vector))
        return doc, pairs, payload

    async def _prune(self, doc_id: str, paths: set[tuple[Any, ...]]) -> None:
        """Removes shared types put too deep one update after the other: past thousands of
        levels, removing them would take more than the stack of the process."""
        if self._roots is None:
            return
        logger.warning("sync: content nested too deep removed from %s", doc_id)
        async with self._locked(doc_id) as room:
            copy: Doc[Any] = Doc()
            copy.apply_update(room.doc.get_update())
            before = copy.get_state()
            prune(copy, self._roots, paths)
            await self._apply_held(None, room, copy.get_update(before), None)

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
            if value is None:
                return "null"
            if isinstance(value, dict):
                if "user" in value:
                    author = self._author_of(peer.principal) if self._author_of else None
                    if author is None:
                        del value["user"]
                    else:
                        value["user"] = {"id": str(author)}
                if not _is_cursor(value.get("cursor")):
                    value["cursor"] = None
            # Written again: what Python reads and browsers do not (NaN) goes no further.
            written = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            # Half a surrogate pair cannot be sent: refused here, not when it is passed on.
            written.encode("utf-8")
            return written
        except (ValueError, RecursionError) as exc:
            raise ProtocolError("invalid awareness state") from exc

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
                room.asked.discard(peer)
                gone = room.awareness.pop(peer, None)
                if gone and room.peers:
                    self._broadcast_awareness(
                        room,
                        peer,
                        [AwarenessEntry(e.client, e.clock + 1, "null") for e in gone.values()],
                    )
                self._free_if_unused(room)


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**53


def _is_position(value: object) -> bool:
    """A Yjs relative position, as its JSON form gives it."""
    if not isinstance(value, dict):
        return False
    ids = [value.get(key) for key in ("type", "item") if value.get(key) is not None]
    name, side = value.get("tname"), value.get("assoc", 0)
    return (
        all(
            isinstance(i, dict) and _is_count(i.get("client")) and _is_count(i.get("clock"))
            for i in ids
        )
        and (name is None or (isinstance(name, str) and len(name) <= 64))
        and (bool(ids) or name is not None)
        and isinstance(side, int)
    )


def _is_cursor(value: object) -> bool:
    """None, or a selection the editors of the others can show: one they cannot read stops
    them from following the page."""
    return value is None or (
        isinstance(value, dict)
        and _is_position(value.get("anchor"))
        and _is_position(value.get("head"))
    )


def _check_state_vector(state_vector: bytes) -> None:
    """A state vector the client can be answered from, read against an empty document."""
    try:
        Doc().get_update(state_vector)
    except ValueError as exc:
        raise ProtocolError("invalid state vector") from exc
