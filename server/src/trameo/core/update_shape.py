"""Shape of a Yjs update, read before it is applied.

Applying an update, drawing it or deleting what it holds goes as deep as its values and its
shared types are nested, in native code on the server and in every client: past a depth no
editor produces, the update is refused. One that depends on changes the document does not
have is told apart: it would wait, and take effect later without having been looked at.

Reads the first encoding of updates (`encodeStateAsUpdate`), without building anything.
"""

import re
from array import array
from bisect import bisect_right
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace

# Nesting of a value (an attribute, a property), and of the shared types of one update.
MAX_VALUE_DEPTH = 100
MAX_TYPE_DEPTH = 250
# Clients (one per opening of a page) named by one update.
MAX_CLIENTS = 100_000

_GC, _DELETED, _JSON, _BINARY, _STRING, _EMBED, _FORMAT, _TYPE, _ANY, _DOC, _SKIP = range(11)
# Shared types that carry a name: XML elements and hooks.
_NAMED_TYPES = (3, 5)
_KNOWN_TYPES = 7
# What an item is in: a top-level type (or nothing), a parent, the parent of a neighbour;
# and a range left out.
_TOP, _INSIDE, _BESIDE, _LEFT_OUT = range(4)
# A string is read to its end even when nothing closes it: no place is read twice.
_JSON_TOKEN = re.compile(rb'"[^"\\]*+(?:\\.[^"\\]*+)*+"?|[\[{]|[\]}]', re.S)

type _Id = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Shape:
    # Nesting of the shared types of the update, those it adds to counted as the first level.
    depth: int
    # Whether it puts shared types inside some the document already has.
    extends: bool
    # Its items, what is gone included: each takes hundreds of bytes once read.
    items: int = 0
    # Those that do not just follow the one before: they may go past others to their place.
    loose: int = 0
    # The bytes of its values that follow each other, as in a list: Yjs keeps them as one item.
    values: int = 0
    # The ranges it deletes, by client: each may cut a text in two.
    deleted: Mapping[int, Sequence[_Id]] = field(default_factory=dict)

    @property
    def cuts(self) -> int:
        return sum(map(len, self.deleted.values()))

    def fresh(self, document: Mapping[int, Sequence[_Id]]) -> int:
        """The ranges it deletes that a document does not have deleted already."""
        count = 0
        for client, ranges in self.deleted.items():
            gone = sorted(document.get(client, ()))
            starts = [start for start, _ in gone]
            for start, end in ranges:
                at = bisect_right(starts, start) - 1
                count += at < 0 or gone[at][1] < end
        return count


class UpdateMalformed(ValueError):
    """The bytes are not an update."""


class UpdateRefused(ValueError):
    """The update goes too deep, or writes where it may not."""


class UpdateIncomplete(ValueError):
    """The update depends on changes the document does not have."""

    def __init__(self, message: str, shape: Shape) -> None:
        super().__init__(message)
        self.shape = shape


class _Reader:
    __slots__ = ("data", "deepest", "pos")

    def __init__(self, data: bytes, deepest: float = MAX_VALUE_DEPTH) -> None:
        self.data = data
        # Levels a value may have.
        self.deepest = deepest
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
        if raw.count(b"[") + raw.count(b"{") <= self.deepest:
            return
        depth = 0
        for token in _JSON_TOKEN.finditer(raw):
            if token[0] in (b"[", b"{"):
                depth += 1
                if depth > self.deepest:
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
                if len(left) > self.deepest:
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


def _find(starts: array[int], low: int, high: int, clock: int) -> int:
    return bisect_right(starts, clock, low, high) - 1


class _Structs:
    """The items of an update: where each starts, and what says which type it is in. A large
    update holds millions of them: they are kept in arrays."""

    def __init__(self) -> None:
        # By client: its items in the arrays below (first, after the last) and the clock
        # after the last one.
        self.spans: dict[int, tuple[int, int, int]] = {}
        # The first clock of each item, and what it is in: a client and a clock, of its
        # parent or of a neighbour in the same parent.
        self.starts = array("Q")
        self.clients = array("Q")
        self.clocks = array("Q")
        self.kinds = bytearray()
        # The items that are shared types.
        self.types = array("Q")
        # What the update refers to and the document does not have: client, clock.
        self.needs = array("Q")
        # The ranges an update leaves out between its items: client, end.
        self.gaps: dict[int, int] = {}
        self.loose = 0
        self.values = 0
        # The end of the last item read and what is on its right, to tell what follows it.
        self.last: tuple[_Id, _Id | None] | None = None

    def add(self, clock: int, kind: int, client: int = 0, inside: int = 0) -> None:
        self.starts.append(clock)
        self.clients.append(client)
        self.clocks.append(inside)
        self.kinds.append(kind)

    def index(self, client: int, clock: int) -> int | None:
        """The item that holds a clock, None when the update does not have it."""
        span = self.spans.get(client)
        if span is None or span[0] == span[1]:
            return None
        if not self.starts[span[0]] <= clock < span[2]:
            return None
        found = _find(self.starts, span[0], span[1], clock)
        return None if self.kinds[found] == _LEFT_OUT else found

    def shape(self) -> Shape:
        """How deep its shared types go, starting from those it does not hold."""
        # Types of the update around each item, plus one; 0: not known yet.
        around = array("I", bytes(4 * len(self.starts))) if self.types else array("I")
        extends = False
        deepest = 0
        path = array("Q")
        on_path = bytearray(len(around))
        for start in self.types:
            current = start
            del path[:]
            while not around[current]:
                kind = self.kinds[current]
                parent = (
                    None
                    if kind == _TOP
                    else self.index(self.clients[current], self.clocks[current])
                )
                if parent is None:
                    extends = extends or kind != _TOP
                    around[current] = 1
                    break
                if on_path[current]:
                    raise UpdateRefused("types inside each other")
                on_path[current] = 1
                path.append(current)
                current = parent
            level = around[current]
            for item in reversed(path):
                level += self.kinds[item] == _INSIDE
                around[item] = level
                on_path[item] = 0
            deepest = max(deepest, around[start])
        return Shape(deepest, extends)

    def item(
        self,
        reader: _Reader,
        info: int,
        client: int,
        clock: int,
        roots: Collection[str] | None,
        known: dict[int, int],
    ) -> int:
        """Reads an item; returns its length."""
        origin = reader.id() if info & 0x80 else None
        right = reader.id() if info & 0x40 else None
        beside = origin if origin is not None else right
        parent: _Id | None = None
        if beside is None:
            if reader.uint() == 1:
                name = reader.text().decode("utf-8")
                if roots is not None and name not in roots:
                    raise UpdateRefused("unknown top-level type")
            else:
                parent = reader.id()
            if info & 0x20:
                reader.text()
        for need in (origin, right, parent):
            if need is not None and need[1] >= known.get(need[0], 0):
                self.needs.extend(need)
        if beside is not None:
            self.add(clock, _BESIDE, *beside)
        elif parent is not None:
            self.add(clock, _INSIDE, *parent)
        else:
            self.add(clock, _TOP)
        if info & 31 == _TYPE:
            self.types.append(len(self.starts) - 1)
        follows = origin is not None and self.last == (origin, right)
        self.loose += not follows
        begin = reader.pos
        length = self.content(reader, info & 31)
        if info & 31 in (_JSON, _ANY) and (follows or length > 1):
            self.values += reader.pos - begin
        self.last = (client, clock + length - 1), right
        return length

    def content(self, reader: _Reader, ref: int) -> int:
        """Goes past what an item holds; returns its length."""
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
        elif ref == _DOC:
            reader.text()
            reader.any()
        else:
            raise UpdateMalformed("unknown content")
        return 1


def _state(encoded: bytes) -> dict[int, int]:
    reader = _Reader(encoded)
    return dict(reader.id() for _ in range(reader.uint()))


def deleted_in(update: bytes) -> Mapping[int, Sequence[_Id]]:
    """The ranges deleted by an update without items."""
    reader = _Reader(update)
    return _deleted(reader) if reader.uint() == 0 else {}


def _deleted(reader: _Reader) -> dict[int, list[_Id]]:
    """By client, the ranges the update deletes: first clock, clock after the last."""
    found: dict[int, list[_Id]] = {}
    for _ in range(reader.uint()):
        ranges = found.setdefault(reader.uint(), [])
        for _ in range(reader.uint()):
            clock = reader.uint()
            ranges.append((clock, clock + reader.uint()))
        if len(found) > MAX_CLIENTS:
            raise UpdateRefused("too many clients")
    return found


def shape_of(
    update: bytes, state: bytes | None = None, roots: Collection[str] | None = None
) -> Shape:
    """The shape of an update. Raises `UpdateMalformed`; `UpdateRefused` when it is nested too deep
    or, with `roots`, writes in a top-level type that is not one of them; and, with `state`
    (the state vector of the document), `UpdateIncomplete` when it depends on changes the
    document does not have."""
    reader = _Reader(update)
    found = _Structs()
    known = {} if state is None else _state(state)
    first: dict[int, int] = {}
    items = 0
    try:
        for _ in range(reader.uint()):
            count, client, clock = reader.uint(), reader.uint(), reader.uint()
            if client in first:
                raise UpdateMalformed("a client given twice")
            if len(first) == MAX_CLIENTS:
                raise UpdateRefused("too many clients")
            first[client] = clock
            items += count
            begin = len(found.starts)
            for _ in range(count):
                info = reader.byte()
                if info & 31 in (_GC, _SKIP):
                    kind = _TOP if info & 31 == _GC else _LEFT_OUT
                    # What is gone is told once, however many pieces it is in.
                    if len(found.starts) == begin or found.kinds[-1] != kind:
                        found.add(clock, kind)
                    clock += reader.uint()
                    if kind == _LEFT_OUT:
                        found.gaps[client] = clock
                else:
                    clock += found.item(reader, info, client, clock, roots, known)
            found.spans[client] = (begin, len(found.starts), clock)
        deleted = _deleted(reader)
    except (IndexError, OverflowError, UnicodeDecodeError) as exc:
        raise UpdateMalformed("truncated or malformed update") from exc
    shape = replace(
        found.shape(), items=items, loose=found.loose, values=found.values, deleted=deleted
    )
    if shape.depth > MAX_TYPE_DEPTH:
        raise UpdateRefused("shared types nested too deep")
    if state is not None:
        needs = found.needs
        if (
            any(clock > known.get(client, 0) for client, clock in first.items())
            or any(found.index(needs[at], needs[at + 1]) is None for at in range(0, len(needs), 2))
            # Left out and not in the document either: what follows would wait for it.
            or any(end > known.get(client, 0) for client, end in found.gaps.items())
            # Deleting what nobody wrote yet would wait as well, and delete it on arrival.
            or any(
                end > max(known.get(client, 0), found.spans.get(client, (0, 0, 0))[2])
                for client, ranges in deleted.items()
                for _, end in ranges
            )
        ):
            raise UpdateIncomplete("changes are missing before these", shape)
    return shape


__all__ = [
    "Shape",
    "UpdateIncomplete",
    "UpdateMalformed",
    "UpdateRefused",
    "deleted_in",
    "shape_of",
]
