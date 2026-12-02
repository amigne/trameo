"""Salles de synchro : un document Yjs chargé en mémoire et les connexions abonnées.

Le hub ne connaît ni HTTP ni les utilisateurs : la couche API lui fournit des `Peer`
(une connexion) et une fonction d'autorisation.

Un refus ne ferme pas la connexion, qui porte d'autres documents : le client reçoit un
message `AUTH` pour ce document. Une autorisation « en attente » (page créée hors ligne,
que l'arbre de l'espace ne contient pas encore côté serveur) est réévaluée après chaque
mise à jour reçue, jusqu'à ce qu'elle devienne un accord ou un refus.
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
    encode_denied,
    encode_sync,
)
from trameo.sync.store import DocStore

logger = logging.getLogger(__name__)

EMPTY_UPDATE = b"\x00\x00"
SNAPSHOT_EVERY = 200
# Abonnements en attente par connexion, au-delà desquels on considère le client fautif.
MAX_PENDING = 256

Action = Literal["read", "write"]
Decision = Literal["allow", "deny", "pending"]
Authorize = Callable[[object, str, Action], Awaitable[Decision]]
# Appelé (sans attente) après chaque mise à jour appliquée, pour les projections. The third
# argument is the principal of the writer, or the one given for a server update (None: the
# server itself).
OnChange = Callable[[str, Doc[Any], object | None], None]


class Peer(Protocol):
    """Une connexion cliente. `send` ne bloque pas : la trame est mise en file."""

    principal: object

    def send(self, data: bytes) -> None: ...

    def close(self) -> None:
        """Ferme la connexion (droits changés) : le client se reconnectera et se réautorisera."""


@dataclass(eq=False)
class Room:
    doc_id: str
    doc: Doc[Any]
    last_update_id: int
    updates_since_snapshot: int
    peers: set[Peer] = field(default_factory=set)
    # Connexions déjà prévenues qu'elles ne peuvent pas écrire ce document.
    read_only: set[Peer] = field(default_factory=set)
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
        self._peers: set[Peer] = set()
        # Abonnements en attente : connexion -> document -> vecteur d'état du client.
        self._pending: dict[Peer, dict[str, bytes]] = {}
        self._retrying = False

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

    def loaded_doc(self, doc_id: str) -> Doc[Any] | None:
        """Le document s'il est en mémoire (un client y est abonné), sans le charger."""
        room = self._rooms.get(doc_id)
        return room.doc if room is not None else None

    def connect(self, peer: Peer) -> None:
        self._peers.add(peer)

    def revoke(self, predicate: Callable[[object], bool]) -> int:
        """Ferme les connexions dont le principal correspond (déconnexion, droits retirés)."""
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
        """Abonnement : on renvoie ce qui manque au client, puis notre propre vecteur d'état."""
        pending = self._pending.get(peer)
        if pending is not None:
            pending.pop(frame.doc_id, None)
        match await self._authorize(peer.principal, frame.doc_id, "read"):
            case "allow":
                await self._join(peer, frame.doc_id, frame.payload)
            case "deny":
                peer.send(encode_denied(frame.doc_id, "read"))
            case "pending":
                waiting = self._pending.setdefault(peer, {})
                if len(waiting) >= MAX_PENDING:
                    raise ProtocolError("trop d'abonnements en attente")
                waiting[frame.doc_id] = frame.payload

    async def _join(self, peer: Peer, doc_id: str, state_vector: bytes) -> None:
        while True:
            room = await self._room(doc_id)
            async with room.lock:
                # La salle a pu être libérée pendant l'attente du verrou : on recommence.
                if self._rooms.get(doc_id) is not room:
                    continue
                self._subscribe(peer, room, state_vector)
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
            if frame.doc_id in self._pending.get(peer, {}):
                # Le client renverra tout à son abonnement (réponse à notre étape 1).
                return
            raise ProtocolError("mise à jour sur un document non abonné")
        if frame.payload == EMPTY_UPDATE:
            return
        if await self._authorize(peer.principal, frame.doc_id, "write") != "allow":
            if peer not in room.read_only:
                room.read_only.add(peer)
                peer.send(encode_denied(frame.doc_id, "write"))
            return
        await self._apply(peer, room, frame.payload)
        if self._pending:
            await self.retry_pending()

    async def apply_server_update(
        self, doc_id: str, payload: bytes, principal: object | None = None
    ) -> None:
        """Mise à jour écrite par le serveur (import) : appliquée, enregistrée, diffusée à
        toutes les connexions abonnées, et transmise aux projections comme les autres.

        Le document est chargé s'il ne l'est pas, puis libéré si personne n'y est abonné.
        `principal` is the account the server writes for (an import), passed to `on_change`.
        """
        room = await self._room(doc_id)
        try:
            await self._apply(None, room, payload, principal)
        finally:
            if not room.peers and self._rooms.get(doc_id) is room:
                del self._rooms[doc_id]
        if self._pending:
            await self.retry_pending()

    async def _apply(
        self, peer: Peer | None, room: Room, payload: bytes, principal: object | None = None
    ) -> None:
        if peer is not None:
            principal = peer.principal
        frame = SyncFrame(room.doc_id, SyncStep.UPDATE, payload)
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
                    self._on_change(room.doc_id, room.doc, principal)
                except Exception:
                    logger.exception("synchro : échec du rappel de changement pour %s", room.doc_id)
            if room.updates_since_snapshot >= SNAPSHOT_EVERY:
                await self._store.snapshot(room.doc_id, room.last_update_id, room.doc.get_update())
                room.updates_since_snapshot = 0

    async def retry_pending(self) -> None:
        """Réévalue les abonnements en attente (après un changement d'arbre, par exemple)."""
        if self._retrying:
            return
        self._retrying = True
        try:
            for peer, waiting in list(self._pending.items()):
                for doc_id, state_vector in list(waiting.items()):
                    if peer not in self._peers or waiting.get(doc_id) is not state_vector:
                        continue
                    decision = await self._authorize(peer.principal, doc_id, "read")
                    if decision == "pending":
                        continue
                    waiting.pop(doc_id, None)
                    if decision == "allow":
                        await self._join(peer, doc_id, state_vector)
                    else:
                        peer.send(encode_denied(doc_id, "read"))
                if not waiting:
                    self._pending.pop(peer, None)
        finally:
            self._retrying = False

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
        self._peers.discard(peer)
        self._pending.pop(peer, None)
        for doc_id, room in list(self._rooms.items()):
            if peer not in room.peers:
                continue
            async with room.lock:
                room.peers.discard(peer)
                room.read_only.discard(peer)
                if not room.peers and self._rooms.get(doc_id) is room:
                    del self._rooms[doc_id]
