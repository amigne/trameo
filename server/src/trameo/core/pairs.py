"""Characters of two UTF-16 units (emoji) that a change cuts in two.

Yjs counts texts in UTF-16 units, so a change may fall between the two halves of a
character: Yjs then puts U+FFFD, the replacement character, in the place of each half. The
library of the server keeps the character whole instead: its text no longer matches the
devices', and what it writes of the document is not read back as it was.

`Pairs` does on the server what Yjs does, before the change is applied.
"""

import contextlib
import re
from array import array
from bisect import bisect_left
from collections.abc import Sequence
from typing import Any

from pycrdt import Doc

from trameo.core.update_shape import _GC as GC
from trameo.core.update_shape import _SKIP as SKIP
from trameo.core.update_shape import _STRING as STRING
from trameo.core.update_shape import UpdateMalformed, _Reader, _state, _Structs

# Places by client, in order.
type _Places = dict[int, array[int]]

# A character of two units, in UTF-8.
_WIDE = re.compile(rb"[\xf0-\xf4][\x80-\xbf]{3}")
_HALVES = "\ufffd\ufffd".encode()


def _find(places: _Places, client: int, clock: int) -> int | None:
    found = places.get(client)
    if found is None:
        return None
    index = bisect_left(found, clock)
    return index if index < len(found) and found[index] == clock else None


class _Scan:
    """What an update cuts, in its own texts and in those of a document. A large one may hold
    millions of items: numbers are kept in arrays."""

    def __init__(self, update: bytes, known: _Places) -> None:
        self._known = known
        self._wide = _WIDE.search(update) is not None
        # The second half of each such character of the update, and where the character is.
        self.lows: _Places = {}
        self.at: _Places = {}
        # The texts that hold them: where their size is, their start and their end.
        self._texts = array("Q")
        # What the update cuts: in the document (client, clock), then in itself (offsets).
        self.hit: set[tuple[int, int]] = set()
        self.places = array("Q")
        # What must be the start of a unit of its own: client, clock.
        self._cuts = array("Q")
        reader = _Reader(update)
        structs = _Structs()
        try:
            for _ in range(reader.uint()):
                count, client, clock = reader.uint(), reader.uint(), reader.uint()
                self._cut(client, clock)
                for _ in range(count):
                    info = reader.byte()
                    if info & 31 in (GC, SKIP):
                        clock += reader.uint()
                    else:
                        clock += self._item(reader, structs, info, client, clock)
            for _ in range(reader.uint()):
                client = reader.uint()
                for _ in range(reader.uint()):
                    start = reader.uint()
                    self._cut(client, start)
                    self._cut(client, start + reader.uint())
        except (IndexError, OverflowError, UnicodeDecodeError) as exc:
            raise UpdateMalformed("truncated or malformed update") from exc
        cut = array("Q")
        for index in range(0, len(self._cuts), 2):
            client = self._cuts[index]
            found = _find(self.lows, client, self._cuts[index + 1])
            if found is not None:
                cut.append(self.at[client][found])
        self._cuts = array("Q")
        self.places = array("Q", sorted(set(cut)))

    def _cut(self, client: int, clock: int) -> None:
        if _find(self._known, client, clock) is not None:
            self.hit.add((client, clock))
        if self._wide:
            self._cuts.append(client)
            self._cuts.append(clock)

    def _item(self, reader: _Reader, structs: _Structs, info: int, client: int, clock: int) -> int:
        origin = reader.id() if info & 0x80 else None
        right = reader.id() if info & 0x40 else None
        if origin is not None:
            self._cut(origin[0], origin[1] + 1)
        if right is not None:
            self._cut(*right)
        if origin is None and right is None:
            if reader.uint() == 1:
                reader.text()
            else:
                reader.id()
            if info & 0x20:
                reader.text()
        if info & 31 != STRING:
            return structs.content(reader, info & 31)
        size_at = reader.pos
        raw = reader.text()
        if raw.isascii():
            return len(raw)
        start = reader.pos - len(raw)
        units = done = 0
        for match in _WIDE.finditer(raw):
            if not done:
                self._texts.extend((size_at, start, reader.pos))
            units += len(raw[done : match.start()].decode("utf-8"))
            self.lows.setdefault(client, array("Q")).append(clock + units + 1)
            self.at.setdefault(client, array("Q")).append(start + match.start())
            units += 2
            done = match.end()
        return units + len(raw[done:].decode("utf-8"))

    def halved(self, update: bytes, places: Sequence[int]) -> bytes:
        """The update with the characters at `places`, in order, replaced by two U+FFFD."""
        out = bytearray()
        copied = 0
        for index in range(0, len(self._texts), 3):
            size_at, start, end = self._texts[index : index + 3]
            first, last = bisect_left(places, start), bisect_left(places, end)
            if first == last:
                continue
            new = bytearray()
            done = start
            for at in places[first:last]:
                new += update[done:at] + _HALVES
                done = at + 4
            new += update[done:end]
            out += update[copied:size_at] + _uint(len(new)) + new
            copied = end
        return bytes(out + update[copied:]) if copied else update


def _uint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


class Pairs:
    """The characters of two units of a document, by their second half."""

    __slots__ = ("_low",)

    def __init__(self, state: bytes | None = None) -> None:
        """`state`: the document, as an update."""
        self._low: _Places = {}
        if state is not None and _WIDE.search(state):
            self._low = _Scan(state, {}).lows

    def look(self, update: bytes) -> _Scan | None:
        """What an update cuts; None when there is nothing to do before it is applied."""
        if not self._low and not _WIDE.search(update):
            return None
        scan = _Scan(update, self._low)
        return scan if scan.hit or scan.lows else None

    def settle(self, scan: _Scan, update: bytes, state: bytes) -> bytes:
        """The update to apply in its place, to a document of this state vector whose
        characters in `scan.hit` were halved (`halve`)."""
        for client, clock in scan.hit:
            index = _find(self._low, client, clock)
            if index is not None:
                del self._low[client][index]
        known = _state(state) if scan.lows else {}
        for client, lows in scan.lows.items():
            first = bisect_left(lows, known.get(client, 0))
            kept = array(
                "Q",
                (
                    low
                    for low, at in zip(lows[first:], scan.at[client][first:], strict=True)
                    if not _holds(scan.places, at)
                ),
            )
            if kept:
                there = self._low.setdefault(client, array("Q"))
                # Versions before 0.4.2 stored updates that waited for earlier ones.
                late = bool(there) and kept[0] < there[-1]
                there.extend(kept)
                if late:
                    self._low[client] = array("Q", sorted(there))
        return scan.halved(update, scan.places)


def _holds(places: Sequence[int], at: int) -> bool:
    index = bisect_left(places, at)
    return index < len(places) and places[index] == at


def halve(state: bytes, hit: set[tuple[int, int]]) -> bytes:
    """A document, as an update, with these characters replaced as Yjs does."""
    if not hit or not _WIDE.search(state):
        return state
    scan = _Scan(state, {})
    found = ((client, _find(scan.lows, client, clock)) for client, clock in hit)
    places = sorted(scan.at[client][index] for client, index in found if index is not None)
    return scan.halved(state, places)


def admit(doc: Doc[Any], pairs: Pairs, update: bytes) -> tuple[Doc[Any], bytes]:
    """The document and the update, ready for the second to be applied to the first: both
    as given, unless the update cuts a character of either."""
    look = pairs.look(update)
    if look is None:
        return doc, update
    if look.hit:
        state = doc.get_update()
        halved = halve(state, look.hit)
        if halved is not state:
            doc = Doc()
            doc.apply_update(halved)
    return doc, pairs.settle(look, update, doc.get_state())


def replay(doc: Doc[Any], pairs: Pairs, update: bytes) -> Doc[Any]:
    """Applies a stored update; returns the document, another one when it had to be made
    again."""
    # Malformed: stored by an earlier version, read as before.
    with contextlib.suppress(UpdateMalformed):
        doc, update = admit(doc, pairs, update)
    doc.apply_update(update)
    return doc


__all__ = ["Pairs", "admit", "halve", "replay"]
