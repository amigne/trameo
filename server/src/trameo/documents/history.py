"""Content side of page history (#87, ADR 0035): blocks of a version, what changed between
two versions, and the entry of an item (title, icon, properties…) at a given time.

Blocks carry no stable id (ADR 0030 gives one only to a block whose link was copied): two
versions are compared as sequences of top-level blocks. Equal blocks match; between two
matches, removed blocks and added ones pair up as edited blocks, the rest being added or
removed.
"""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Literal

from pycrdt import Doc, Map

from trameo.blocks import Node
from trameo.documents.search_text import page_content
from trameo.documents.tree import PAGES

Mark = Literal["added", "edited"]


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
    matcher = SequenceMatcher(a=old, b=new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            diff.added.extend(range(j1, j2))
        elif tag == "delete":
            diff.removed += i2 - i1
        elif tag == "replace":
            paired = min(i2 - i1, j2 - j1)
            diff.edited.extend(range(j1, j1 + paired))
            diff.added.extend(range(j1 + paired, j2))
            diff.removed += (i2 - i1) - paired
    return diff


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

    def merge(self, other: ContentChanges) -> None:
        self.added |= other.added
        self.edited |= other.edited
        self.added_count += other.added_count
        self.edited_count += other.edited_count
        self.removed_count += other.removed_count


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
