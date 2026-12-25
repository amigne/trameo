"""Generic ProseMirror JSON → Markdown and plain text conversion.

Exact mirror of `packages/editor/src/markdown.ts`: any rule changed here must be changed
there too, and the cases of `fixtures/blocks` check it on both sides.
"""

import json
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from trameo.blocks.content import Node
from trameo.blocks.migrations import stored_version

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from trameo.blocks.registry import BlockConverter, MarkConverter

# Characters a conversion may add from outside the content it converts (titles of pages,
# tables of contents, paths of files), all of them together.
MAX_ADDED = 2_000_000

_INLINE_ESCAPE = re.compile(r"[\\`*_\[\]~<]")
_LINE_START = re.compile(r"^(#|>|-|\+|\d+[.)])")


def escape_markdown(text: str) -> str:
    return _INLINE_ESCAPE.sub(lambda m: "\\" + m.group(0), text)


def escape_line_start(text: str) -> str:
    """Keeps a line of text from being read as a heading, a quote or a list."""
    match = _LINE_START.match(text)
    if not match:
        return text
    token = match.group(1)
    if token[0].isdigit():
        return f"{token[:-1]}\\{token[-1]}{text[len(token) :]}"
    return "\\" + text


def indent_lines(text: str, prefix: str, first: str | None = None) -> str:
    first = prefix if first is None else first
    lines = []
    for i, line in enumerate(text.split("\n")):
        p = first if i == 0 else prefix
        lines.append(p.rstrip() if line == "" else p + line)
    return "\n".join(lines)


def stable_json(value: Any) -> str:
    """JSON with sorted keys, identical to `stableJson` on the client."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _attrs(node: Node) -> Mapping[str, Any]:
    attrs = node.get("attrs")
    return attrs if isinstance(attrs, Mapping) else {}


def _same_mark(a: Node, b: Node) -> bool:
    return a.get("type") == b.get("type") and stable_json(_attrs(a)) == stable_json(_attrs(b))


class MarkdownSerializer:
    """Implements the conversion context (`MarkdownContext`) passed to blocks."""

    def __init__(
        self, blocks: Mapping[str, BlockConverter], marks: Mapping[str, MarkConverter]
    ) -> None:
        self._blocks = blocks
        self._marks = marks
        # Opening order of marks: the order of their declaration in the modules.
        self._rank = {name: i for i, name in enumerate(marks)}
        self._footnotes: list[str] = []
        self._page_title: Callable[[str], str | None] | None = None
        self._page_aliases: Callable[[str], list[str] | None] | None = None
        self._page_target: Callable[[str, str | None], str | None] | None = None
        # Document being converted (the table of contents reads its headings).
        self.root: Node | None = None
        self._added = 0
        self._whole: dict[Callable[[Node], str], str] = {}

    def document(
        self,
        doc: Node,
        page_title: Callable[[str], str | None] | None = None,
        page_aliases: Callable[[str], list[str] | None] | None = None,
        page_target: Callable[[str, str | None], str | None] | None = None,
    ) -> str:
        """Full document, followed by the definitions of the footnotes."""
        self._footnotes = []
        self._page_title = page_title
        self._page_aliases = page_aliases
        self._page_target = page_target
        self.root = doc
        self._added = 0
        self._whole = {}
        try:
            body = self.blocks(doc.get("content"))
            notes = "\n".join(
                indent_lines(escape_markdown(note), "    ", f"[^{i}]: ")
                for i, note in enumerate(self._footnotes, start=1)
            )
            parts = [part for part in (body, notes) if part != ""]
            return "" if not parts else "\n\n".join(parts) + "\n"
        finally:
            self._footnotes = []
            self._page_title = None
            self._page_aliases = None
            self._page_target = None
            self.root = None
            self._whole = {}

    def _room_for(self, text: str) -> bool:
        """Counts a text added from outside the content; False past `MAX_ADDED`."""
        self._added += len(text)
        return self._added <= MAX_ADDED

    def of_document(self, write: Callable[[Node], str]) -> str:
        """What `write` gives for the whole document, computed once however many blocks show
        it; "" past `MAX_ADDED` characters in all."""
        if self.root is None:
            return ""
        if write not in self._whole:
            self._whole[write] = write(self.root)
        text = self._whole[write]
        return text if self._room_for(text) else ""

    def footnote(self, text: str) -> str:
        self._footnotes.append(text)
        return f"[^{len(self._footnotes)}]"

    def page_title(self, page_id: str) -> str | None:
        title = None if self._page_title is None else self._page_title(page_id)
        return title if title is not None and self._room_for(title) else None

    def page_aliases(self, page_id: str) -> list[str] | None:
        return None if self._page_aliases is None else self._page_aliases(page_id)

    def page_link_target(self, page_id: str, anchor: str | None) -> str | None:
        """Where a link to a page goes in an export of files (#12); None: the address of
        the page in the application."""
        target = None if self._page_target is None else self._page_target(page_id, anchor)
        return target if target is not None and self._room_for(target) else None

    def document_text(self, doc: Node) -> str:
        return self.text(doc).strip()

    def blocks(self, nodes: Sequence[Node] | None, separator: str = "\n\n") -> str:
        parts = (self.block(node) for node in nodes or [])
        return separator.join(part for part in parts if part != "")

    def _converter(self, node: Node) -> BlockConverter | None:
        """The block's converter, unless the block is newer than its module (#227)."""
        converter = self._blocks.get(node.get("type", ""))
        if converter is None or stored_version(node) > converter.version:
            return None
        return converter

    def block(self, node: Node) -> str:
        converter = self._converter(node)
        if converter is not None and converter.to_markdown is not None:
            try:
                return converter.to_markdown(node, self)
            except RecursionError:
                # Written again without its converter, each level would double the work.
                raise
            except Exception:
                # A module's converter that fails costs its block, not the whole export
                # (#556): the block is written as if its module were missing.
                logger.warning("markdown: block %s not converted", node.get("type"), exc_info=True)
        return self._fallback(node)

    def _fallback(self, node: Node) -> str:
        """Block without a conversion (missing module or a block that declares none)."""
        content = node.get("content") or []
        if not content:
            return f"<!-- trameo:{node.get('type', '')} {stable_json(dict(_attrs(node)))} -->"
        if any(child.get("type") == "text" for child in content):
            return self.inline(node)
        return self.blocks(content)

    def _mark_markdown(self, mark: Node) -> MarkConverter | None:
        return self._marks.get(mark.get("type", ""))

    def inline(self, node: Node) -> str:
        out: list[str] = []
        open_marks: list[Node] = []

        def close(keep: int) -> None:
            while len(open_marks) > keep:
                mark = open_marks.pop()
                converter = self._mark_markdown(mark)
                if converter is not None:
                    out.append(converter.close(_attrs(mark)))

        for child in node.get("content") or []:
            marks = sorted(
                (m for m in child.get("marks") or [] if self._mark_markdown(m) is not None),
                key=lambda m: self._rank.get(m.get("type", ""), 0),
            )
            common = 0
            while (
                common < len(open_marks)
                and common < len(marks)
                and _same_mark(open_marks[common], marks[common])
            ):
                common += 1
            close(common)
            for mark in marks[common:]:
                converter = self._mark_markdown(mark)
                if converter is not None:
                    out.append(converter.open(_attrs(mark)))
                open_marks.append(mark)
            if child.get("type") == "text":
                raw = any((c := self._mark_markdown(m)) is not None and c.raw for m in open_marks)
                value = str(child.get("text", ""))
                out.append(value if raw else escape_markdown(value))
            else:
                out.append(self.block(child))
        close(0)
        return "".join(out)

    def text(self, node: Node) -> str:
        if node.get("type") == "text":
            return str(node.get("text", ""))
        converter = self._converter(node)
        if converter is not None and converter.plain_text is not None:
            try:
                return converter.plain_text(node, self)
            except RecursionError:
                raise
            except Exception:
                logger.warning("text: block %s not converted", node.get("type"), exc_info=True)
        content = node.get("content") or []
        inline = any(child.get("type") == "text" for child in content)
        return ("" if inline else "\n").join(self.text(child) for child in content)

    def indent(self, text: str, prefix: str, first: str | None = None) -> str:
        """Past `MAX_ADDED`, the text is left as it is: each level of nesting would write
        the prefix on every line again."""
        self._added += (text.count("\n") + 1) * len(prefix)
        if self._added > MAX_ADDED:
            return (prefix if first is None else first) + text
        return indent_lines(text, prefix, first)

    def escape(self, text: str) -> str:
        return escape_markdown(text)
