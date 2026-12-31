"""Translating a page without its layout (ADR 0063): the texts of its content are taken out
as segments, and put back translated in a copy.

A segment is the text of one block (a paragraph, a heading, a cell…) or of one attribute
holding text (the title of a tab, a footnote). A model only sees segments, as text with
numbered tags:

- `<g1>…</g1>` stands for a passage with formatting or a link;
- `<x2/>` stands for what is not translated: inline code, an address, a formula, a mention,
  a date, a link to a page.

What the tags stand for never leaves the server and always comes back from the original: an
answer can change words only, never a link, a block or a formatting. An answer whose tags
are not those of its segment is refused.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from trameo.blocks.content import Node
from trameo.blocks.registry import BlockRegistry

# Blocks whose text is not translated.
OPAQUE_BLOCKS = frozenset({"codeBlock"})
# Marks whose text is not translated.
OPAQUE_MARKS = frozenset({"code"})
# Inline nodes: a block holding one of them, or text, is a segment.
INLINE = frozenset({"text", "hardBreak", "date", "mention", "pageLink", "footnote", "mathInline"})

# An e-mail address starts where a word does: a long text is read once.
_ADDRESS = re.compile(r"(?:https?://|www\.|mailto:)\S+|(?<![^\s@])[^\s@]+@[^\s@]+\.[^\s@]+")
_LETTER = re.compile(r"[^\W\d_]")
_TOKEN = re.compile(r"<(g)(\d+)>|</(g)(\d+)>|<(x)(\d+)\s*/>")
_SPACES = re.compile(r"\s+")

type Path = tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Segment:
    """A text to translate: of the block at `path`, or of its attribute `attr`."""

    path: Path
    attr: str | None
    text: str
    # What the numbered tags stand for; empty for an attribute.
    parts: tuple[Node, ...] = ()


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _unescape(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _translatable(text: str) -> bool:
    return _LETTER.search(text) is not None


def _pieces(node: Node) -> list[Node]:
    """A text split around the addresses written in it, which are not translated."""
    text = node["text"]
    found: list[Node] = []
    at = 0
    for match in _ADDRESS.finditer(text):
        if match.start() > at:
            found.append({**node, "text": text[at : match.start()]})
        found.append({**node, "text": match.group()})
        at = match.end()
    if at < len(text):
        found.append({**node, "text": text[at:]})
    return found


def _opaque(node: Node) -> bool:
    if node.get("type") != "text":
        return True
    if any(mark.get("type") in OPAQUE_MARKS for mark in node.get("marks") or []):
        return True
    return _ADDRESS.fullmatch(node["text"]) is not None


def _of_block(node: Node, path: Path) -> Segment | None:
    """The text of a block with its inline content."""
    written: list[str] = []
    parts: list[Node] = []
    words = False
    for child in node.get("content") or []:
        for piece in _pieces(child) if child.get("type") == "text" else [child]:
            if _opaque(piece):
                parts.append(piece)
                written.append(f"<x{len(parts)}/>")
                continue
            words = words or _translatable(piece["text"])
            if piece.get("marks"):
                parts.append(piece)
                written.append(f"<g{len(parts)}>{_escape(piece['text'])}</g{len(parts)}>")
            else:
                written.append(_escape(piece["text"]))
    return Segment(path, None, "".join(written), tuple(parts)) if words else None


def segments_of(doc: Node, registry: BlockRegistry) -> list[Segment]:
    """The texts of a content, in reading order."""
    found: list[Segment] = []

    def walk(node: Node, path: Path) -> None:
        kind = str(node.get("type"))
        attrs: Mapping[str, Any] = node.get("attrs") or {}
        for attr in registry.texts.get(kind, ()):
            value = attrs.get(attr)
            if isinstance(value, str) and _translatable(value):
                found.append(Segment(path, attr, _escape(value)))
        children = node.get("content") or []
        if kind in OPAQUE_BLOCKS or not children:
            return
        if any(child.get("type") in INLINE for child in children):
            segment = _of_block(node, path)
            if segment is not None:
                found.append(segment)
        for index, child in enumerate(children):
            if child.get("type") != "text":
                walk(child, (*path, index))

    walk(doc, ())
    return found


def _outer(text: str) -> tuple[str, str]:
    """The spaces around a text, kept as they were."""
    start = text[: len(text) - len(text.lstrip())]
    return start, text[len(text.rstrip()) :] if text.strip() else ""


def _text(value: str, marks: list[Node] | None) -> Node:
    node: dict[str, Any] = {"type": "text", "text": value}
    if marks:
        node["marks"] = marks
    return node


def translated(segment: Segment, answer: str) -> str | list[Node] | None:
    """What an answer gives in place of a segment: the value of an attribute, or the inline
    content of a block. None: the answer cannot be used."""
    before, after = _outer(segment.text)
    answer = before + answer.strip() + after
    if segment.attr is not None:
        text = _unescape(answer)
        # The lines of a footnote are kept; a title has only one.
        return text if text.strip() else None
    nodes: list[Node] = []
    used: set[int] = set()
    inside: int | None = None
    at = 0

    def write(raw: str) -> None:
        text = _SPACES.sub(" ", _unescape(raw))
        if text:
            nodes.append(_text(text, segment.parts[inside - 1].get("marks") if inside else None))

    for token in _TOKEN.finditer(answer):
        write(answer[at : token.start()])
        at = token.end()
        opened, closed, alone = token.group(2), token.group(4), token.group(6)
        number = int(opened or closed or alone)
        if not 1 <= number <= len(segment.parts):
            return None
        opaque = _opaque(segment.parts[number - 1])
        if closed:
            if inside != number:
                return None
            inside = None
            continue
        # Each tag once, and none inside another.
        if number in used or inside is not None or opaque != bool(alone):
            return None
        used.add(number)
        if alone:
            nodes.append(segment.parts[number - 1])
        else:
            inside = number
    if inside is not None or len(used) != len(segment.parts):
        return None
    write(answer[at:])
    if not any(n.get("type") == "text" and _translatable(n["text"]) for n in nodes):
        return None
    return nodes


def single_runs(segment: Segment) -> list[Segment]:
    """The same text cut at its tags, for a model that cannot keep them: each run is
    translated alone, and `joined` puts them together."""
    runs: list[Segment] = []
    at = 0
    for token in [*_TOKEN.finditer(segment.text), None]:
        end = token.start() if token else len(segment.text)
        run = segment.text[at:end]
        if _translatable(_unescape(run)):
            runs.append(Segment((*segment.path, at), "run", run))
        at = token.end() if token else end
    return runs


def joined(segment: Segment, runs: Sequence[tuple[Segment, str]]) -> str:
    """The answer of a segment made of the answers of its runs."""
    out: list[str] = []
    at = 0
    for run, answer in runs:
        start = run.path[-1]
        before, after = _outer(run.text)
        # No tag can come from a run.
        text = _escape(_unescape(answer.strip()))
        out += [segment.text[at:start], before, text, after]
        at = start + len(run.text)
    return "".join([*out, segment.text[at:]])


def rebuilt(doc: Node, answers: Sequence[tuple[Segment, str | list[Node]]]) -> Node:
    """A copy of the content with its texts replaced."""
    by_path: dict[Path, list[tuple[Segment, str | list[Node]]]] = {}
    for segment, value in answers:
        by_path.setdefault(segment.path, []).append((segment, value))
    # The blocks whose inline content is replaced: what stays in it was changed in place.

    def walk(node: Node, path: Path) -> Node:
        out = dict(node)
        children = node.get("content")
        if children:
            out["content"] = [
                child if child.get("type") == "text" else walk(child, (*path, index))
                for index, child in enumerate(children)
            ]
        for segment, value in by_path.get(path, ()):
            if segment.attr is not None:
                out["attrs"] = {**(out.get("attrs") or {}), segment.attr: value}
            elif isinstance(value, list):
                # The inline nodes kept (`<x…/>`) may hold a translated attribute.
                changed = {
                    id(child): new
                    for child, new in zip(children or (), out.get("content") or (), strict=True)
                }
                out["content"] = [changed.get(id(n), n) for n in value]
        return out

    return walk(doc, ())


def flattened(doc: Node, containers: frozenset[str]) -> Node:
    """A copy where the blocks showing content from elsewhere (`containers`) are replaced by
    that content; one with nothing to show, by an empty line (its parent needs a block)."""

    def children(nodes: Sequence[Node]) -> list[Node]:
        out: list[Node] = []
        for node in nodes:
            if node.get("type") in containers:
                out += children(node.get("content") or [{"type": "paragraph"}])
            else:
                out.append(walk(node))
        return out

    def walk(node: Node) -> Node:
        inner = node.get("content")
        return {**node, "content": children(inner)} if inner else node

    return walk(doc)
