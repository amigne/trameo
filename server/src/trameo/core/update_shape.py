"""Shape of a Yjs update, read before it is applied.

Applying an update, drawing it or deleting what it holds goes as deep as its values and its
shared types are nested, in native code on the server and in every client: past a depth no
editor produces, the update is refused. One that depends on changes the document does not
have is told apart: it would wait, and take effect later without having been looked at.

Reads the first encoding of updates (`encodeStateAsUpdate`), without building anything.
"""

import re
from bisect import bisect_right
from collections.abc import Collection
from dataclasses import dataclass

# Nesting of a value (an attribute, a property), and of the shared types of one update.
MAX_VALUE_DEPTH = 100
MAX_TYPE_DEPTH = 250

_GC, _DELETED, _JSON, _BINARY, _STRING, _EMBED, _FORMAT, _TYPE, _ANY, _DOC, _SKIP = range(11)
# Shared types that carry a name: XML elements and hooks.
_NAMED_TYPES = (3, 5)
_KNOWN_TYPES = 7
# A string is read to its end even when nothing closes it: no place is read twice.
_JSON_TOKEN = re.compile(rb'"[^"\\]*+(?:\\.[^"\\]*+)*+"?|[\[{]|[\]}]', re.S)

type _Id = tuple[int, int]


class UpdateMalformed(ValueError):
    """The bytes are not an update."""


class UpdateRefused(ValueError):
    """The update goes too deep, or writes where it may not."""


class UpdateIncomplete(ValueError):
    """The update depends on changes the document does not have."""


@dataclass(frozen=True, slots=True)
class Shape:
    # Nesting of the shared types of the update, those it adds to counted as the first level.
    depth: int
    # Whether it puts shared types inside some the document already has.
    extends: bool


class _Reader:
    __slots__ = ("data", "pos")

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def byte(self) -> int:
        value = self.data[self.pos]
        self.pos += 1
        return value

    def uint(self) -> int:
        data, pos = self.data, self.pos
        value = shift = 0
        while True:
            byte = data[pos]
            pos += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                self.pos = pos
                return value
            shift += 7
            if shift > 70:
                raise UpdateMalformed("number too long")

    def skip(self, count: int) -> None:
        self.pos += count
        if self.pos > len(self.data):
            raise UpdateMalformed("truncated")

    def text(self) -> bytes:
        size = self.uint()
        start = self.pos
        self.skip(size)
        return self.data[start : self.pos]

    def id(self) -> _Id:
        return self.uint(), self.uint()

    def json(self) -> None:
        raw = self.text()
        if raw.count(b"[") + raw.count(b"{") <= MAX_VALUE_DEPTH:
            return
        depth = 0
        for token in _JSON_TOKEN.finditer(raw):
            if token[0] in (b"[", b"{"):
                depth += 1
                if depth > MAX_VALUE_DEPTH:
                    raise UpdateRefused("value nested too deep")
            elif token[0] in (b"]", b"}"):
                depth -= 1

    def any(self) -> None:
        """Goes past a value, its nesting counted."""
        # Values left to read at each level, and whether each comes after a key.
        left, keyed = [1], [False]
        while left:
            if left[-1] == 0:
                left.pop()
                keyed.pop()
                continue
            left[-1] -= 1
            if keyed[-1]:
                self.text()
            kind = self.byte()
            if kind in (127, 126, 121, 120):
                continue
            if kind == 125:
                while self.byte() >= 0x80:
                    pass
            elif kind == 124:
                self.skip(4)
            elif kind in (123, 122):
                self.skip(8)
            elif kind in (119, 116):
                self.text()
            elif kind in (118, 117):
                if len(left) > MAX_VALUE_DEPTH:
                    raise UpdateRefused("value nested too deep")
                left.append(self.uint())
                keyed.append(kind == 118)
            else:
                raise UpdateMalformed("unknown value")


def _units(raw: bytes) -> int:
    """Length of a text as Yjs counts it, in UTF-16 units."""
    if raw.isascii():
        return len(raw)
    return len(raw.decode("utf-8").encode("utf-16-le")) // 2


class _Structs:
    """The items of an update: where each starts, and what says which type it is in."""

    def __init__(self) -> None:
        # By client: the first clock of each item, and the clock after the last one.
        self.starts: dict[int, list[int]] = {}
        self.ends: dict[int, int] = {}
        # What each item is in: its parent, or a neighbour (True) in the same parent; None
        # at the top level.
        self.within: dict[int, list[tuple[_Id, bool] | None]] = {}
        self.types: list[_Id] = []
        self.needs: set[_Id] = set()
        # The ranges an update leaves out between its items: (client, first clock, end).
        self.gaps: list[tuple[int, int, int]] = []
        self._left_out: dict[int, set[int]] = {}

    def gap(self, client: int, start: int, end: int) -> None:
        self.gaps.append((client, start, end))
        self._left_out.setdefault(client, set()).add(start)

    def holds(self, item: _Id) -> bool:
        starts = self.starts.get(item[0])
        if not starts or not starts[0] <= item[1] < self.ends[item[0]]:
            return False
        left_out = self._left_out.get(item[0])
        if not left_out:
            return True
        return starts[bisect_right(starts, item[1]) - 1] not in left_out

    def shape(self) -> Shape:
        """How deep its shared types go, starting from those it does not hold."""
        # Types of the update around an item.
        around: dict[_Id, int] = {}
        extends = False
        for start in self.types:
            path: dict[_Id, int] = {}
            current = start
            while current not in around:
                index = bisect_right(self.starts[current[0]], current[1]) - 1
                within = self.within[current[0]][index]
                if within is None or not self.holds(within[0]):
                    extends = extends or within is not None
                    around[current] = 0
                    break
                if current in path:
                    raise UpdateRefused("types inside each other")
                path[current] = 0 if within[1] else 1
                current = within[0]
            level = around[current]
            for item, more in reversed(path.items()):
                level += more
                around[item] = level
        deepest = max((around[item] + 1 for item in self.types), default=0)
        return Shape(deepest, extends)

    def item(self, reader: _Reader, info: int, item: _Id, roots: Collection[str] | None) -> int:
        """Reads an item; returns its length."""
        origin = reader.id() if info & 0x80 else None
        right = reader.id() if info & 0x40 else None
        within: tuple[_Id, bool] | None = None
        self.needs.update(i for i in (origin, right) if i is not None)
        beside = origin if origin is not None else right
        if beside is not None:
            within = (beside, True)
        else:
            if reader.uint() == 1:
                name = reader.text().decode("utf-8")
                if roots is not None and name not in roots:
                    raise UpdateRefused("unknown top-level type")
            else:
                parent = reader.id()
                self.needs.add(parent)
                within = (parent, False)
            if info & 0x20:
                reader.text()
        self.within[item[0]].append(within)
        return self._content(reader, info & 31, item)

    def _content(self, reader: _Reader, ref: int, item: _Id) -> int:
        if ref == _DELETED:
            return reader.uint()
        if ref == _STRING:
            return _units(reader.text())
        if ref in (_JSON, _ANY):
            count = reader.uint()
            for _ in range(count):
                if ref == _JSON:
                    reader.json()
                else:
                    reader.any()
            return count
        if ref == _BINARY:
            reader.text()
        elif ref == _EMBED:
            reader.json()
        elif ref == _FORMAT:
            reader.text()
            reader.json()
        elif ref == _TYPE:
            kind = reader.uint()
            if kind >= _KNOWN_TYPES:
                raise UpdateMalformed("unknown shared type")
            if kind in _NAMED_TYPES:
                reader.text()
            self.types.append(item)
        elif ref == _DOC:
            reader.text()
            reader.any()
        else:
            raise UpdateMalformed("unknown content")
        return 1


def _state(encoded: bytes) -> dict[int, int]:
    reader = _Reader(encoded)
    return dict(reader.id() for _ in range(reader.uint()))


def _deleted(reader: _Reader) -> list[tuple[int, int]]:
    """By client, the clock after each range the update deletes."""
    ends: list[tuple[int, int]] = []
    for _ in range(reader.uint()):
        client = reader.uint()
        for _ in range(reader.uint()):
            clock = reader.uint()
            ends.append((client, clock + reader.uint()))
    return ends


def shape_of(
    update: bytes, state: bytes | None = None, roots: Collection[str] | None = None
) -> Shape:
    """The shape of an update. Raises `UpdateMalformed`; `UpdateRefused` when it is nested too deep
    or, with `roots`, writes in a top-level type that is not one of them; and, with `state`
    (the state vector of the document), `UpdateIncomplete` when it depends on changes the
    document does not have."""
    reader = _Reader(update)
    found = _Structs()
    first: dict[int, int] = {}
    try:
        for _ in range(reader.uint()):
            count, client, clock = reader.uint(), reader.uint(), reader.uint()
            if client in first:
                raise UpdateMalformed("a client given twice")
            first[client] = clock
            starts = found.starts[client] = []
            found.within[client] = []
            for _ in range(count):
                info = reader.byte()
                starts.append(clock)
                if info & 31 in (_GC, _SKIP):
                    found.within[client].append(None)
                    length = reader.uint()
                    if info & 31 == _SKIP:
                        found.gap(client, clock, clock + length)
                    clock += length
                else:
                    clock += found.item(reader, info, (client, clock), roots)
            found.ends[client] = clock
        # What it deletes, read only to tell an update that is whole from one that is not.
        deleted = [] if state is None else _deleted(reader)
    except (IndexError, UnicodeDecodeError) as exc:
        raise UpdateMalformed("truncated or malformed update") from exc
    shape = found.shape()
    if shape.depth > MAX_TYPE_DEPTH:
        raise UpdateRefused("shared types nested too deep")
    if state is not None:
        known = _state(state)
        if (
            any(clock > known.get(client, 0) for client, clock in first.items())
            or any(
                item[1] >= known.get(item[0], 0) and not found.holds(item) for item in found.needs
            )
            # Left out and not in the document either: what follows would wait for it.
            or any(end > known.get(client, 0) for client, _, end in found.gaps)
            # Deleting what nobody wrote yet would wait as well, and delete it on arrival.
            or any(
                end > max(known.get(client, 0), found.ends.get(client, 0))
                for client, end in deleted
            )
        ):
            raise UpdateIncomplete("changes are missing before these")
    return shape


__all__ = ["Shape", "UpdateIncomplete", "UpdateMalformed", "UpdateRefused", "shape_of"]
