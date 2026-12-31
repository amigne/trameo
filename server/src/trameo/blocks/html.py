"""Conversion of a page to HTML, for the exports (#101, ADR 0064).

Everything a block writes goes through `escape` or `attributes`: the pages of an export are
opened from a disk or put on a web site, where a script of theirs would run.
"""

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from html import escape as escape_html
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlsplit

from trameo.blocks.content import Node
from trameo.blocks.markdown import MAX_ADDED, MarkdownSerializer
from trameo.blocks.migrations import stored_version

if TYPE_CHECKING:
    from trameo.blocks.registry import BlockConverter, MarkConverter

logger = logging.getLogger(__name__)

# Addresses a link of an export may open. Anything else is written as text.
_SCHEMES = frozenset({"http", "https", "mailto", "tel"})
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class HtmlContext(Protocol):
    """Conversion tools given to blocks for HTML (server only)."""

    def blocks(self, nodes: Sequence[Node] | None) -> str: ...
    def inline(self, node: Node) -> str: ...
    def text(self, node: Node) -> str: ...
    def escape(self, text: str) -> str: ...
    def footnote(self, text: str) -> str: ...
    def anchor(self, name: str) -> str: ...
    def page_title(self, page_id: str) -> str | None: ...
    def page_aliases(self, page_id: str) -> list[str] | None: ...
    def page_href(self, page_id: str, anchor: str | None) -> str | None: ...
    def of_document(self, write: Callable[[Node], str]) -> str: ...


type HtmlConverter = Callable[[Node, HtmlContext], str]


def escape(text: str) -> str:
    return escape_html(text, quote=True)


def attributes(**values: object) -> str:
    """Attributes of a tag, each after a space, without those that are None or False."""
    return "".join(
        f" {name.rstrip('_').replace('_', '-')}"
        + ("" if value is True else f'="{escape(str(value))}"')
        for name, value in values.items()
        if value is not None and value is not False
    )


def safe_href(href: object) -> str | None:
    """An address a link may open: a web, mail or phone one, or one within the export."""
    if not isinstance(href, str):
        return None
    # As a browser reads it: a space is part of the address (#1165), a line break is not.
    address = _CONTROL.sub("", href).strip().replace(" ", "%20")
    try:
        scheme = urlsplit(address).scheme.lower()
    except ValueError:
        return None
    if scheme:
        return address if scheme in _SCHEMES else None
    # `//host` would be a file server when the page is opened from a disk; a browser reads
    # a backslash as `/`.
    outside = address.startswith("\\") or address.replace("\\", "/").startswith("//")
    return address if address and not outside else None


def _attrs(node: Node) -> Mapping[str, Any]:
    attrs = node.get("attrs")
    return attrs if isinstance(attrs, Mapping) else {}


class HtmlSerializer:
    """The HTML of one page. Implements `HtmlContext`; made anew for each page."""

    def __init__(
        self,
        blocks: Mapping[str, BlockConverter],
        marks: Mapping[str, MarkConverter],
        *,
        page_title: Callable[[str], str | None] | None = None,
        page_aliases: Callable[[str], list[str] | None] | None = None,
        page_href: Callable[[str, str | None], str | None] | None = None,
    ) -> None:
        from trameo.blocks.core_html import CORE_BLOCKS, CORE_MARKS

        self._blocks = blocks
        self._core_blocks = CORE_BLOCKS
        self._marks = CORE_MARKS
        self._rank = {name: i for i, name in enumerate(marks)}
        self._plain = MarkdownSerializer(blocks, marks)
        self._page_title = page_title
        self._page_aliases = page_aliases
        self._page_href = page_href
        self._footnotes: list[str] = []
        self._anchors: set[str] = set()
        self._root: Node | None = None
        self._added = 0
        self._whole: dict[Callable[[Node], str], str] = {}

    def document(self, doc: Node) -> str:
        """The content, followed by its footnotes."""
        self._root = doc
        body = self.blocks(doc.get("content"))
        if not self._footnotes:
            return body
        notes = "\n".join(
            f'<li id="fn-{i}">{escape(note)} <a href="#fnref-{i}">↩</a></li>'
            for i, note in enumerate(self._footnotes, start=1)
        )
        return f'{body}\n<section class="footnotes"><ol>\n{notes}\n</ol></section>'

    def _room_for(self, text: str) -> bool:
        """Counts a text added from outside the content; False past `MAX_ADDED`."""
        self._added += len(text)
        return self._added <= MAX_ADDED

    def of_document(self, write: Callable[[Node], str]) -> str:
        """What `write` gives for the whole document, computed once however many blocks
        show it; "" past `MAX_ADDED` characters in all."""
        if self._root is None:
            return ""
        if write not in self._whole:
            self._whole[write] = write(self._root)
        text = self._whole[write]
        return text if self._room_for(text) else ""

    def footnote(self, text: str) -> str:
        self._footnotes.append(text)
        i = len(self._footnotes)
        return f'<sup class="note"><a id="fnref-{i}" href="#fn-{i}">{i}</a></sup>'

    def anchor(self, name: str) -> str:
        """The `id` attribute of a place links go to; "" if the page already has it."""
        if not name or name in self._anchors:
            return ""
        self._anchors.add(name)
        return attributes(id=name)

    def page_title(self, page_id: str) -> str | None:
        title = None if self._page_title is None else self._page_title(page_id)
        return title if title is not None and self._room_for(title) else None

    def page_aliases(self, page_id: str) -> list[str] | None:
        return None if self._page_aliases is None else self._page_aliases(page_id)

    def page_href(self, page_id: str, anchor: str | None) -> str | None:
        """Where a link to a page goes: its file, else its address in the application;
        None when neither is known."""
        href = None if self._page_href is None else self._page_href(page_id, anchor)
        return href if href is not None and self._room_for(href) else None

    def escape(self, text: str) -> str:
        return escape(text)

    def text(self, node: Node) -> str:
        return self._plain.text(node)

    def blocks(self, nodes: Sequence[Node] | None) -> str:
        parts = (self.block(node) for node in nodes or [])
        return "\n".join(part for part in parts if part)

    def _write(self, node: Node) -> HtmlConverter | None:
        kind = node.get("type", "")
        converter = self._blocks.get(kind)
        # A block newer than its module (#227) is read as one of a missing module.
        if converter is None or stored_version(node) > converter.version:
            return None
        return converter.to_html or self._core_blocks.get(kind)

    def block(self, node: Node) -> str:
        write = self._write(node)
        if write is not None:
            try:
                return write(node, self)
            except RecursionError:
                raise
            except Exception:
                # A module's converter that fails costs its block, not the whole export.
                logger.warning("html: block %s not converted", node.get("type"), exc_info=True)
        return self._fallback(node)

    def _fallback(self, node: Node) -> str:
        """A block that does not say how it is written in HTML: its content, else its text."""
        content = node.get("content") or []
        if any(child.get("type") == "text" for child in content):
            return f"<p>{self.inline(node)}</p>"
        if content:
            return self.blocks(content)
        text = self.text(node).strip()
        if not text:
            return ""
        return f"<pre>{escape(text)}</pre>" if "\n" in text else f"<p>{escape(text)}</p>"

    def inline(self, node: Node) -> str:
        """The texts of a block, with their marks. Neighbours sharing a mark share its tag."""
        out: list[str] = []
        open_: list[tuple[str, str]] = []
        for child in node.get("content") or []:
            marks = sorted(
                (m for m in child.get("marks") or [] if m.get("type") in self._marks),
                key=lambda m: self._rank.get(m.get("type", ""), len(self._rank)),
            )
            tags = [t for m in marks if (t := self._marks[m["type"]](_attrs(m))) is not None]
            common = 0
            while common < min(len(open_), len(tags)) and open_[common] == tags[common]:
                common += 1
            out += [close for _, close in reversed(open_[common:])]
            out += [start for start, _ in tags[common:]]
            open_ = [*open_[:common], *tags[common:]]
            if child.get("type") == "text":
                out.append(escape(str(child.get("text", ""))))
            else:
                out.append(self.block(child))
        out += [close for _, close in reversed(open_)]
        return "".join(out)


__all__ = [
    "HtmlContext",
    "HtmlConverter",
    "HtmlSerializer",
    "attributes",
    "escape",
    "safe_href",
]
