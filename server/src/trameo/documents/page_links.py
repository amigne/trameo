"""Links between pages read from the Yjs documents (#98, ADR 0056). They live with the
documents, which own their format; the links module gets these readers injected.

- **content links**: in a page's content, a link node to a page (`pageLink`, ADR 0009) or
  a link mark to an address of the application (`/p/<page>`, `/p/<page>#<block>`: a link
  to a block is a link to its page, ADR 0030), with the text of the block around it;
- **relation links**: the values of the relation properties (#318) of the pages of a root
  document, or of the rows of a database document. Reverse relations and rollups are
  computed from these, they are not links.

Pure functions, no database: the projector feeds them documents. Links to the page itself
are left out; a page linked several times is given once per kind (the first excerpt).
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pycrdt import Doc, Map, XmlFragment

from trameo.blocks import Node, fragment_to_json
from trameo.blocks.content import MAX_DEPTH
from trameo.documents.properties import PROP_PREFIX, normalize_value, read_properties
from trameo.documents.tree import CONTENT, PAGES

LinkKind = Literal["content", "relation"]

# Characters of the block kept around a link.
EXCERPT_LENGTH = 160
# An address of the application, relative or absolute: `/p/<page>` or `/p/<page>#<anchor>`.
_APP_LINK = re.compile(r"^(?:https?://[^/\s]+)?/p/([0-9a-fA-F-]{36})(?:[#?].*)?$")


@dataclass(frozen=True, slots=True)
class PageLink:
    source_id: UUID
    target_id: UUID
    kind: LinkKind
    # Text of the block around a content link; None for a relation.
    excerpt: str | None = None


def _uuid(value: object) -> UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def _text_attr(node: Node, name: str) -> str:
    value = (node.get("attrs") or {}).get(name)
    return value if isinstance(value, str) else ""


def _inline_text(node: Node) -> str:
    kind = node.get("type")
    if kind == "text":
        text = node.get("text")
        return text if isinstance(text, str) else ""
    if kind == "pageLink":
        return _text_attr(node, "label") or _text_attr(node, "alias") or _text_attr(node, "title")
    if kind == "mention":
        label = _text_attr(node, "label")
        return f"@{label}" if label else ""
    if kind == "hardBreak":
        return " "
    return "".join(_inline_text(child) for child in node.get("content") or [])


def _link_target(node: Node) -> UUID | None:
    """The page an inline node links to, or None."""
    if node.get("type") == "pageLink":
        return _uuid((node.get("attrs") or {}).get("pageId"))
    for mark in node.get("marks") or []:
        if mark.get("type") != "link":
            continue
        href = (mark.get("attrs") or {}).get("href")
        match = _APP_LINK.match(href.strip()) if isinstance(href, str) else None
        if match is not None:
            return _uuid(match.group(1))
    return None


def excerpt_around(text: str, start: int, end: int, length: int = EXCERPT_LENGTH) -> str:
    """`text` cut to about `length` characters around `text[start:end]`, with "…" where it
    was cut, spaces folded."""
    if len(text) > length:
        middle = (start + end) // 2
        first = max(0, min(middle - length // 2, len(text) - length))
        last = first + length
        text = ("…" if first > 0 else "") + text[first:last] + ("…" if last < len(text) else "")
    return " ".join(text.split())


def _blocks_links(node: Node, depth: int = 0) -> Iterator[tuple[UUID, str]]:
    """(target, excerpt) of each link of a content, in the order of the content. Blocks
    nested deeper than `MAX_DEPTH` are not read (#556)."""
    if depth > MAX_DEPTH:
        return
    children = node.get("content") or []
    found: list[tuple[UUID, int, int]] = []
    text = ""
    for child in children:
        piece = _inline_text(child) if _is_inline(child) else ""
        target = _link_target(child) if _is_inline(child) else None
        if target is not None:
            found.append((target, len(text), len(text) + len(piece)))
        text += piece
    for target, start, end in found:
        # PostgreSQL refuses a NUL character.
        yield target, excerpt_around(text, start, end).replace("\0", "")
    for child in children:
        if not _is_inline(child):
            yield from _blocks_links(child, depth + 1)


_INLINE = frozenset({"text", "pageLink", "mention", "hardBreak", "date"})


def _is_inline(node: Node) -> bool:
    return node.get("type") in _INLINE


def content_links(page_id: UUID, content: Node) -> list[PageLink]:
    """Pages linked from a content (ProseMirror JSON), once each, in order."""
    seen: dict[UUID, PageLink] = {}
    for target, excerpt in _blocks_links(content):
        if target != page_id and target not in seen:
            seen[target] = PageLink(page_id, target, "content", excerpt or None)
    return list(seen.values())


def relation_links(doc: Doc[Any]) -> list[PageLink]:
    """Pages linked by the relation properties of the pages of a document: a root document
    (ordinary pages), or a database document (its rows)."""
    relations = [p for p in read_properties(doc) if p.type == "relation"]
    if not relations:
        return []
    found: dict[tuple[UUID, UUID], PageLink] = {}
    for key, entry in doc.get(PAGES, type=Map).items():
        source = _uuid(key)
        if source is None or not isinstance(entry, Map):
            continue
        for prop in relations:
            for value in normalize_value(prop, entry.get(PROP_PREFIX + prop.id)) or []:
                target = _uuid(value)
                if target is not None and target != source:
                    found.setdefault((source, target), PageLink(source, target, "relation"))
    return list(found.values())


def page_doc_links(page_id: UUID, doc: Doc[Any]) -> Sequence[PageLink]:
    """Links read from a page's document: its content, and the relations of its rows when
    it is a database."""
    content = fragment_to_json(doc.get(CONTENT, type=XmlFragment))
    return [*content_links(page_id, content), *relation_links(doc)]


def root_doc_links(doc: Doc[Any]) -> Sequence[PageLink]:
    """Links read from a workspace root document: the relations of its pages."""
    return relation_links(doc)


__all__ = [
    "EXCERPT_LENGTH",
    "PageLink",
    "content_links",
    "excerpt_around",
    "page_doc_links",
    "relation_links",
    "root_doc_links",
]
