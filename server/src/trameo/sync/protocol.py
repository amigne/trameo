"""Encodage binaire compatible lib0 (Yjs) et trames multiplexées de Trameo.

Une connexion WebSocket `/sync` transporte plusieurs documents. Chaque trame binaire est :

    varString(doc_id) · varUint(type) · contenu

`type` et `contenu` suivent `y-protocols` :

- 0 SYNC : varUint(sous-type) · varUint8Array(données)
  - 0 STEP1 : vecteur d'état du client
  - 1 STEP2 : mises à jour manquantes
  - 2 UPDATE : mise à jour incrémentale
- 1 AWARENESS : varUint8Array(mise à jour d'awareness), relayée telle quelle
- 2 AUTH (serveur vers client seulement) : varUint(0 = refusé) · varString(raison),
  `read` (document inaccessible) ou `write` (lecture seule)

Les chaînes sont en UTF-8 et préfixées par leur longueur **en octets**, comme dans lib0.
"""

import re
from dataclasses import dataclass
from enum import IntEnum

MAX_FRAME_BYTES = 16 * 1024 * 1024
DOC_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ProtocolError(ValueError):
    """Trame illisible ou non conforme."""


class MessageType(IntEnum):
    SYNC = 0
    AWARENESS = 1
    AUTH = 2


class SyncStep(IntEnum):
    STEP1 = 0
    STEP2 = 1
    UPDATE = 2


def encode_var_uint(value: int) -> bytes:
    if value < 0:
        raise ValueError("entier négatif")
    out = bytearray()
    while value > 0x7F:
        out.append(0x80 | (value & 0x7F))
        value >>= 7
    out.append(value)
    return bytes(out)


def encode_var_bytes(data: bytes) -> bytes:
    return encode_var_uint(len(data)) + data


def encode_var_string(text: str) -> bytes:
    return encode_var_bytes(text.encode("utf-8"))


class Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    def var_uint(self) -> int:
        value = 0
        shift = 0
        while True:
            if self._pos >= len(self._data):
                raise ProtocolError("entier tronqué")
            byte = self._data[self._pos]
            self._pos += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7
            if shift > 63:
                raise ProtocolError("entier trop long")

    def var_bytes(self) -> bytes:
        length = self.var_uint()
        end = self._pos + length
        if end > len(self._data):
            raise ProtocolError("données tronquées")
        chunk = self._data[self._pos : end]
        self._pos = end
        return chunk

    def var_string(self) -> str:
        try:
            return self.var_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("chaîne UTF-8 invalide") from exc

    def rest(self) -> bytes:
        chunk = self._data[self._pos :]
        self._pos = len(self._data)
        return chunk


@dataclass(frozen=True, slots=True)
class SyncFrame:
    doc_id: str
    step: SyncStep
    payload: bytes


@dataclass(frozen=True, slots=True)
class AwarenessFrame:
    doc_id: str
    payload: bytes


Frame = SyncFrame | AwarenessFrame


def decode_frame(data: bytes) -> Frame:
    if len(data) > MAX_FRAME_BYTES:
        raise ProtocolError("trame trop grande")
    reader = Reader(data)
    doc_id = reader.var_string()
    if not DOC_ID_PATTERN.fullmatch(doc_id):
        raise ProtocolError("identifiant de document invalide")
    try:
        kind = MessageType(reader.var_uint())
    except ValueError as exc:
        raise ProtocolError("type de message inconnu") from exc
    if kind is MessageType.AWARENESS:
        return AwarenessFrame(doc_id, reader.var_bytes())
    if kind is MessageType.AUTH:
        raise ProtocolError("message réservé au serveur")
    try:
        step = SyncStep(reader.var_uint())
    except ValueError as exc:
        raise ProtocolError("étape de synchro inconnue") from exc
    return SyncFrame(doc_id, step, reader.var_bytes())


def encode_sync(doc_id: str, step: SyncStep, payload: bytes) -> bytes:
    return (
        encode_var_string(doc_id)
        + encode_var_uint(MessageType.SYNC)
        + encode_var_uint(step)
        + encode_var_bytes(payload)
    )


def encode_awareness(doc_id: str, payload: bytes) -> bytes:
    return (
        encode_var_string(doc_id)
        + encode_var_uint(MessageType.AWARENESS)
        + encode_var_bytes(payload)
    )


PERMISSION_DENIED = 0


def encode_denied(doc_id: str, reason: str) -> bytes:
    """Refus d'accès à un document (`y-protocols/auth`, message « permission denied »)."""
    return (
        encode_var_string(doc_id)
        + encode_var_uint(MessageType.AUTH)
        + encode_var_uint(PERMISSION_DENIED)
        + encode_var_string(reason)
    )
