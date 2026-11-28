"""Salles de synchro : un document Yjs chargé en mémoire et les connexions abonnées.

Le hub ne connaît ni HTTP ni les utilisateurs : la couche API lui fournit des `Peer`
(une connexion) et une fonction d'autorisation.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pycrdt import Doc

from trameo.sync.protocol import (
    AwarenessFrame,
    Frame,
    ProtocolError,
    SyncFrame,
    SyncStep,
    encode_awareness,
    encode_sync,
)
from trameo.sync.store import DocStore

logger = logging.getLogger(__name__)

EMPTY_UPDATE = b"\x00\x00"
SNAPSHOT_EVERY = 200

Action = Literal["read", "write"]
Authorize = Callable[[object, str, Action], Awaitable[bool]]
# Appelé (sans attente) après chaque mise à jour appliquée, pour les projections.
OnChange = Callable[[str, Doc[Any]], None]


class PermissionDenied(Exception):
    def __init__(self, doc_id: str, action: Action) -> None:
        super().__init__(f"{action} refusé sur {doc_id}")
        self.doc_id = doc_id
        self.action = action


class Peer(Protocol):
    """Une connexion cliente. `send` ne bloque pas : la trame est mise en file."""

    principal: object

    def send(self, data: bytes) -> None: ...


@dataclass(eq=False)
class Room:
    doc_id: str
    doc: Doc[Any]
    last_update_id: int
    updates_since_snapshot: int
    peers: set[Peer] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class SyncHub:
    def __init__(
        self, store: DocStore, authorize: Authorize, on_change: OnChange | None = None
    ) -> None:
        self._store = store
        self._authorize = authorize
        self._on_change = on_change
        self._rooms: dict[str, Room] = {}
        self._loading: dict[str, asyncio.Task[Room]] = {}

    @property
    def open_rooms(self) -> int:
        return len(self._rooms)

    async def _room(self, doc_id: str) -> Room:
        room = self._rooms.get(doc_id)
        if room is not None:
            return room
        task = self._loading.get(doc_id)
        if task is None:
            task = asyncio.create_task(self._load(doc_id))
            self._loading[doc_id] = task
        try:
            return await task
        finally:
            self._loading.pop(doc_id, None)

    async def _load(self, doc_id: str) -> Room:
        loaded = await self._store.load(doc_id)
        room = Room(doc_id, loaded.doc, loaded.last_update_id, loaded.updates_since_snapshot)
        self._rooms[doc_id] = room
        return room

    async def _require(self, peer: Peer, doc_id: str, action: Action) -> None:
        if not await self._authorize(peer.principal, doc_id, action):
            raise PermissionDenied(doc_id, action)

    async def handle(self, peer: Peer, frame: Frame) -> None:
        match frame:
            case SyncFrame(step=SyncStep.STEP1):
                await self._on_step1(peer, frame)
            case SyncFrame():
                await self._on_update(peer, frame)
            case AwarenessFrame():
                await self._on_awareness(peer, frame)

    async def _on_step1(self, peer: Peer, frame: SyncFrame) -> None:
        """Abonnement : on renvoie ce qui manque au client, puis notre propre vecteur d'état."""
        await self._require(peer, frame.doc_id, "read")
        while True:
            room = await self._room(frame.doc_id)
            async with room.lock:
                # La salle a pu être libérée pendant l'attente du verrou : on recommence.
                if self._rooms.get(frame.doc_id) is not room:
                    continue
                self._subscribe(peer, room, frame.payload)
                return

    def _subscribe(self, peer: Peer, room: Room, state_vector: bytes) -> None:
        try:
            missing = room.doc.get_update(state_vector)
        except ValueError as exc:
            raise ProtocolError("vecteur d'état invalide") from exc
        room.peers.add(peer)
        peer.send(encode_sync(room.doc_id, SyncStep.STEP2, missing))
        peer.send(encode_sync(room.doc_id, SyncStep.STEP1, room.doc.get_state()))

    async def _on_update(self, peer: Peer, frame: SyncFrame) -> None:
        room = self._rooms.get(frame.doc_id)
        if room is None or peer not in room.peers:
            raise ProtocolError("mise à jour sur un document non abonné")
        if frame.payload == EMPTY_UPDATE:
            return
        await self._require(peer, frame.doc_id, "write")
        async with room.lock:
            try:
                room.doc.apply_update(frame.payload)
            except ValueError as exc:
                raise ProtocolError("mise à jour Yjs invalide") from exc
            room.last_update_id = await self._store.append(room.doc_id, frame.payload)
            room.updates_since_snapshot += 1
            message = encode_sync(room.doc_id, SyncStep.UPDATE, frame.payload)
            for other in room.peers:
                if other is not peer:
                    other.send(message)
            if self._on_change is not None:
                try:
                    self._on_change(room.doc_id, room.doc)
                except Exception:
                    logger.exception("synchro : échec du rappel de changement pour %s", room.doc_id)
            if room.updates_since_snapshot >= SNAPSHOT_EVERY:
                await self._store.snapshot(room.doc_id, room.last_update_id, room.doc.get_update())
                room.updates_since_snapshot = 0

    async def _on_awareness(self, peer: Peer, frame: AwarenessFrame) -> None:
        room = self._rooms.get(frame.doc_id)
        if room is None or peer not in room.peers:
            return
        message = encode_awareness(room.doc_id, frame.payload)
        for other in room.peers:
            if other is not peer:
                other.send(message)

    async def disconnect(self, peer: Peer) -> None:
        """Désabonne la connexion partout et libère les documents qui n'ont plus d'abonné."""
        for doc_id, room in list(self._rooms.items()):
            if peer not in room.peers:
                continue
            async with room.lock:
                room.peers.discard(peer)
                if not room.peers and self._rooms.get(doc_id) is room:
                    del self._rooms[doc_id]
