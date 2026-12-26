"""Characters of two UTF-16 units (emoji) that a change cuts in two.

Yjs counts texts in UTF-16 units, so a change may fall between the two halves of a
character: Yjs then puts U+FFFD, the replacement character, in the place of each half. The
library of the server keeps the character whole instead: its text no longer matches the
devices', and what it writes of the document is not read back as it was.

`Pairs` does on the server what Yjs does, before the change is applied.
"""

import math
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
        # What it holds without a gap: client, start, end.
        self.runs = array("Q")
        # What must be the start of a unit of its own: client, clock.
        self._cuts = array("Q")
        # What is refused for its depth is refused before: this may already be stored.
        reader = _Reader(update, math.inf)
        structs = _Structs()
        try:
            for _ in range(reader.uint()):
                count, client, clock = reader.uint(), reader.uint(), reader.uint()
                since = clock
                for _ in range(count):
                    info = reader.byte()
                    if info & 31 == SKIP:
                        self.runs.extend((client, since, clock))
                        clock += reader.uint()
                        since = clock
                    elif info & 31 == GC:
                        clock += reader.uint()
                    else:
                        clock += self._item(reader, structs, info, client, clock)
                self.runs.extend((client, since, clock))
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

    def settle(self, scan: _Scan, update: bytes, state: bytes) -> tuple[Pairs, bytes]:
        """The update to apply in its place, to a document of this state vector whose
        characters in `scan.hit` were halved (`halve`), and the characters it then has. These
        stay as they are: the update may still be refused."""
        after = Pairs()
        after._low = dict(self._low)
        gone: dict[int, list[int]] = {}
        for client, clock in scan.hit:
            gone.setdefault(client, []).append(clock)
        for client, clocks in gone.items():
            after._low[client] = _without(self._low[client], sorted(clocks))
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
                there = after._low.get(client, array("Q")) + kept
                # Versions before 0.4.2 stored updates that waited for earlier ones.
                late = len(there) > len(kept) and kept[0] < there[-len(kept) - 1]
                after._low[client] = array("Q", sorted(there)) if late else there
        return after, scan.halved(update, scan.places)


def _without(places: array[int], gone: Sequence[int]) -> array[int]:
    """`places` without some of them, both in order: copied once, however many go."""
    out = array("Q")
    done = 0
    for clock in gone:
        index = bisect_left(places, clock, done)
        if index < len(places) and places[index] == clock:
            out.extend(places[done:index])
            done = index + 1
    out.extend(places[done:])
    return out


def _holds(places: Sequence[int], at: int) -> bool:
    index = bisect_left(places, at)
    return index < len(places) and places[index] == at


def halve(state: bytes, hit: set[tuple[int, int]]) -> bytes:
    """A document or a change, as an update, with these characters replaced as Yjs does."""
    if not hit or not _WIDE.search(state):
        return state
    scan = _Scan(state, {})
    places = sorted(
        scan.at[client][index]
        for client, lows in scan.lows.items()
        for index, low in enumerate(lows)
        if (client, low) in hit
    )
    return scan.halved(state, places)


def admit(doc: Doc[Any], pairs: Pairs, update: bytes) -> tuple[Doc[Any], Pairs, bytes]:
    """The document and the update, ready for the second to be applied to the first, and the
    characters the document then has: all as given, unless the update cuts a character of either."""
    look = pairs.look(update)
    if look is None:
        return doc, pairs, update
    if look.hit:
        state = doc.get_update()
        halved = halve(state, look.hit)
        if halved is not state:
            doc = Doc()
            doc.apply_update(halved)
    return doc, *pairs.settle(look, update, doc.get_state())


class Cuts:
    """What a series of updates, read in order, cuts. A character once cut stays so: replaced
    from the start, it gives the same text at the end, and the document is made only once."""

    def __init__(self) -> None:
        self._low: _Places = {}
        self._hit: set[tuple[int, int]] = set()
        # What was read of each client, from its start and without a gap.
        self._ends: dict[int, int] = {}

    def read(self, update: bytes) -> None:
        """To be called with every update, in order."""
        try:
            scan = _Scan(update, self._low)
        except UpdateMalformed:
            # Stored by an earlier version, applied as it is.
            return
        self._hit |= scan.hit
        for index in range(0, len(scan.runs), 3):
            client, start, end = scan.runs[index : index + 3]
            read = self._ends.get(client, 0)
            if start <= read:
                self._ends[client] = max(read, end)
            # What is sent again is not read again: only its first content counts.
            self._add(scan, client, max(start, read), end)

    def _add(self, scan: _Scan, client: int, start: int, end: int) -> None:
        lows = scan.lows.get(client)
        if lows is None or start >= end:
            return
        first, last = bisect_left(lows, start), bisect_left(lows, end)
        if first == last:
            return
        there = self._low.setdefault(client, array("Q"))
        # Versions before 0.4.2 stored updates that waited for earlier ones.
        mixed = bool(there) and lows[first] <= there[-1]
        there.extend(lows[first:last])
        if mixed:
            self._low[client] = array("Q", sorted(set(there)))
        for low, at in zip(lows[first:last], scan.at[client][first:last], strict=True):
            if _holds(scan.places, at):
                self._hit.add((client, low))

    def halved(self, update: bytes) -> bytes:
        """One of the updates, ready to be applied."""
        try:
            return halve(update, self._hit)
        except UpdateMalformed:
            return update

    def pairs(self) -> Pairs:
        """The characters still whole after the updates."""
        pairs = Pairs()
        for client, lows in self._low.items():
            whole = array("Q", (low for low in lows if (client, low) not in self._hit))
            if whole:
                pairs._low[client] = whole
        return pairs


def settled(updates: Sequence[bytes]) -> tuple[list[bytes], Pairs]:
    """The updates that make a document, ready to be applied one after the other, and the
    characters of the document they give."""
    if not any(_WIDE.search(update) for update in updates):
        return list(updates), Pairs()
    cuts = Cuts()
    for update in updates:
        cuts.read(update)
    return [cuts.halved(update) for update in updates], cuts.pairs()


__all__ = ["Cuts", "Pairs", "admit", "halve", "settled"]
