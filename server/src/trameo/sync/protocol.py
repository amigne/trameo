"""lib0-compatible (Yjs) binary encoding and Trameo's multiplexed frames.

A `/sync` WebSocket connection carries several documents. Each binary frame is:

    varString(doc_id) · varUint(type) · contenu

`type` and `content` follow `y-protocols`:

- 0 SYNC: varUint(subtype) · varUint8Array(data)
  - 0 STEP1: the client's state vector
  - 1 STEP2: missing updates
  - 2 UPDATE: incremental update
- 1 AWARENESS: varUint8Array(awareness update): varUint(count) · count ×
  (varUint(client id) · varUint(clock) · varString(JSON state, `null` once gone)).
  The server keeps the last state of each client of a page and stamps who it is (#88).
- 2 AUTH (server to client only): varUint(0 = refused) · varString(reason),
  `read` (document not accessible) or `write` (read-only)

Strings are UTF-8 and prefixed by their length **in bytes**, as in lib0.
"""

import re
from dataclasses import dataclass
from enum import IntEnum

MAX_FRAME_BYTES = 16 * 1024 * 1024
# Presence (cursor, name, colour) of one client fits in a few hundred bytes: a bigger
# awareness update is refused, the server would copy it to every peer of the page (#206).
MAX_AWARENESS_BYTES = 64 * 1024
DOC_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ProtocolError(ValueError):
    """Unreadable or non-conforming frame."""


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
        raise ValueError("negative integer")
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
                raise ProtocolError("truncated integer")
            byte = self._data[self._pos]
            self._pos += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7
            if shift > 63:
                raise ProtocolError("integer too long")

    def var_bytes(self) -> bytes:
        length = self.var_uint()
        end = self._pos + length
        if end > len(self._data):
            raise ProtocolError("truncated data")
        chunk = self._data[self._pos : end]
        self._pos = end
        return chunk

    def var_string(self) -> str:
        try:
            return self.var_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("invalid UTF-8 string") from exc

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
        raise ProtocolError("frame too large")
    reader = Reader(data)
    doc_id = reader.var_string()
    if not DOC_ID_PATTERN.fullmatch(doc_id):
        raise ProtocolError("invalid document id")
    try:
        kind = MessageType(reader.var_uint())
    except ValueError as exc:
        raise ProtocolError("unknown message type") from exc
    if kind is MessageType.AWARENESS:
        payload = reader.var_bytes()
        if len(payload) > MAX_AWARENESS_BYTES:
            raise ProtocolError("awareness update too large")
        return AwarenessFrame(doc_id, payload)
    if kind is MessageType.AUTH:
        raise ProtocolError("message reserved for the server")
    try:
        step = SyncStep(reader.var_uint())
    except ValueError as exc:
        raise ProtocolError("unknown sync step") from exc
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


# Clients of one awareness update: one per tab in practice.
MAX_AWARENESS_ENTRIES = 32


@dataclass(frozen=True, slots=True)
class AwarenessEntry:
    client: int
    clock: int
    state: str


_EXACT = 2**53


def decode_awareness(payload: bytes) -> list[AwarenessEntry]:
    reader = Reader(payload)
    count = reader.var_uint()
    if count > MAX_AWARENESS_ENTRIES:
        raise ProtocolError("too many awareness entries")
    entries = [
        AwarenessEntry(reader.var_uint(), reader.var_uint(), reader.var_string())
        for _ in range(count)
    ]
    if reader.rest():
        raise ProtocolError("trailing awareness data")
    # Past what a browser counts exactly, a client would not read the message at all.
    if any(entry.client >= _EXACT or entry.clock >= _EXACT for entry in entries):
        raise ProtocolError("awareness number too large")
    return entries


def encode_awareness_update(entries: list[AwarenessEntry]) -> bytes:
    out = bytearray(encode_var_uint(len(entries)))
    for entry in entries:
        out += encode_var_uint(entry.client) + encode_var_uint(entry.clock)
        out += encode_var_string(entry.state)
    return bytes(out)


PERMISSION_DENIED = 0


def encode_denied(doc_id: str, reason: str) -> bytes:
    """Refusal of access to a document (`y-protocols/auth`, "permission denied" message)."""
    return (
        encode_var_string(doc_id)
        + encode_var_uint(MessageType.AUTH)
        + encode_var_uint(PERMISSION_DENIED)
        + encode_var_string(reason)
    )
