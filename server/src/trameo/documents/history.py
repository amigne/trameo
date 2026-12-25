"""Content side of page history (#87, ADR 0035): blocks of a version, what changed between
two versions, and the entry of an item (title, icon, properties…) at a given time.

Blocks carry no stable id (ADR 0030 gives one only to a block whose link was copied): two
versions are compared as sequences of top-level blocks. Equal blocks match; between two
matches, removed blocks and added ones pair up as edited blocks, the rest being added or
removed.
"""

import json
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Literal

from pycrdt import Doc, Map

from trameo.blocks import Node
from trameo.documents.search_text import page_content
from trameo.documents.tree import PAGES

Mark = Literal["added", "edited"]
# Pairs of equal blocks looked at when two versions are compared.
MAX_MATCHES = 200_000
# Blocks of one version times those of the other, once what is the same around them is left
# out.
MAX_PAIRS = 10_000_000


def blocks_of(doc: Doc[Any]) -> list[Node]:
    """Top-level blocks of a page document."""
    content = page_content(doc).get("content")
    return list(content) if isinstance(content, list) else []


def block_key(block: Node) -> str:
    """A block's identity for comparison: its whole content."""
    return json.dumps(block, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@dataclass(slots=True)
class BlockDiff:
    added: list[int] = field(default_factory=list)
    edited: list[int] = field(default_factory=list)
    removed: int = 0


def block_diff(before: Sequence[Node], after: Sequence[Node]) -> BlockDiff:
    """Indices in `after` of the added and edited blocks, and how many were removed."""
    old = [block_key(b) for b in before]
    new = [block_key(b) for b in after]
    diff = BlockDiff()
    # Most changes touch a few blocks: what is the same around them is left out.
    head, tail = _same_around(old, new)
    old, new = old[head : len(old) - tail], new[head : len(new) - tail]
    for i1, i2, j1, j2 in _differences(old, new):
        first, paired = j1 + head, min(i2 - i1, j2 - j1)
        diff.edited.extend(range(first, first + paired))
        diff.added.extend(range(first + paired, j2 + head))
        diff.removed += (i2 - i1) - paired
    return diff


def _same_around(old: Sequence[str], new: Sequence[str]) -> tuple[int, int]:
    """How many blocks are the same at the start, then at the end of what is left."""
    shortest = min(len(old), len(new))
    head = 0
    while head < shortest and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < shortest - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    return head, tail


type _Range = tuple[int, int, int, int]


def _cost(old: Sequence[str], new: Sequence[str]) -> tuple[int, int]:
    counts = Counter(old)
    return len(old) * len(new), sum(counts[key] for key in new)


def _matched(old: list[str], new: list[str]) -> list[_Range]:
    opcodes = SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes()
    return [(i1, i2, j1, j2) for tag, i1, i2, j1, j2 in opcodes if tag != "equal"]


def _differences(old: list[str], new: list[str]) -> list[_Range]:
    """What differs, as ranges of both sides. When comparing everything would take too long
    (long versions, many equal blocks such as empty lines), the blocks found once on each side
    are matched first, then what lies between them, while it stays quick."""
    pairs, matches = _cost(old, new)
    if pairs <= MAX_PAIRS and matches <= MAX_MATCHES:
        return _matched(old, new)
    found: list[_Range] = []
    pairs_left, matches_left = MAX_PAIRS, MAX_MATCHES
    i = j = 0
    for next_i, next_j in [*_unique_matches(old, new), (len(old), len(new))]:
        head, tail = _same_around(old[i:next_i], new[j:next_j])
        i1, i2, j1, j2 = i + head, next_i - tail, j + head, next_j - tail
        i, j = next_i + 1, next_j + 1
        if i1 == i2 and j1 == j2:
            continue
        between = old[i1:i2], new[j1:j2]
        pairs, matches = _cost(*between)
        if pairs > pairs_left or matches > matches_left:
            found.append((i1, i2, j1, j2))
            continue
        pairs_left -= pairs
        matches_left -= matches
        found.extend((a + i1, b + i1, c + j1, d + j1) for a, b, c, d in _matched(*between))
    return found


def _unique_matches(old: list[str], new: list[str]) -> list[tuple[int, int]]:
    """The blocks found once on each side, as many as can be matched without crossing."""
    olds, news = Counter(old), Counter(new)
    place = {key: index for index, key in enumerate(new) if news[key] == 1}
    # The longest sequence that rises on both sides: `ends[n]` ends one of n + 1 matches.
    ends: list[int] = []
    steps: list[tuple[int, int, int | None]] = []
    last: list[int] = []
    for index, key in enumerate(old):
        if olds[key] != 1 or key not in place:
            continue
        at = bisect_left(ends, place[key])
        steps.append((index, place[key], last[at - 1] if at else None))
        ends[at : at + 1] = [place[key]]
        last[at : at + 1] = [len(steps) - 1]
    out: list[tuple[int, int]] = []
    step = last[-1] if last else None
    while step is not None:
        a, b, step = steps[step]
        out.append((a, b))
    return out[::-1]


@dataclass(slots=True)
class ContentChanges:
    """What one person's changes did to the content, gathered over their runs of updates:
    the blocks as they left them (by key), and counts for the summary."""

    added: set[str] = field(default_factory=set)
    edited: set[str] = field(default_factory=set)
    added_count: int = 0
    edited_count: int = 0
    removed_count: int = 0

    def record(self, before: Sequence[Node], after: Sequence[Node]) -> None:
        diff = block_diff(before, after)
        for index in diff.added:
            self.added.add(block_key(after[index]))
        for index in diff.edited:
            self.edited.add(block_key(after[index]))
        self.added_count += len(diff.added)
        self.edited_count += len(diff.edited)
        self.removed_count += diff.removed


def marks(blocks: Sequence[Node], changes: Iterable[ContentChanges]) -> list[tuple[int, Mark]]:
    """Blocks of a version left as some changes made them: (index, added or edited). A
    block changed again afterwards by someone else is no longer theirs, and not marked."""
    added: set[str] = set()
    edited: set[str] = set()
    for change in changes:
        added |= change.added
        edited |= change.edited
    found: list[tuple[int, Mark]] = []
    for index, block in enumerate(blocks):
        key = block_key(block)
        if key in edited:
            found.append((index, "edited"))
        elif key in added:
            found.append((index, "added"))
    return found


def entry_values(doc: Doc[Any], item_id: str) -> dict[str, Any] | None:
    """An item's entry in a document's item map, as plain values (a title as text)."""
    entry = doc.get(PAGES, type=Map).get(item_id)
    if not isinstance(entry, Map):
        return None
    values = entry.to_py()
    return values if isinstance(values, dict) else None
