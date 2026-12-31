"""Markdown to Trameo blocks (ProseMirror JSON), for the import (ADR 0010).

Recognizes GitHub's Markdown (tables, strikethrough, tasks, footnotes, math) and Obsidian's
additions (`[[links]]`, `![[embeds]]`, `> [!type]` callouts, `==highlight==`,
task statuses, `📅`), Notion's `<aside>` and Joplin's `<details>`. Whatever has no
equivalent becomes an imported block, which keeps the source.

Resolution of links and files is given by the source (`Resolver`): the converter knows
neither the archive nor the ids.
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from urllib.parse import unquote, urlsplit
from uuid import UUID

import yaml
from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.footnote import footnote_plugin

from trameo.core.i18n import tr

type Node = dict[str, Any]

MAX_TEXT = 5 * 1024 * 1024
# HTML elements converted inside one another; deeper ones are kept as imported blocks.
MAX_NESTING = 20
# Blocks of a page at most; past it, its Markdown is kept as it is, like a text too long.
MAX_BLOCKS = 110_000


@dataclass(frozen=True, slots=True)
class PageTarget:
    page_id: UUID
    title: str


@dataclass(frozen=True, slots=True)
class FileTarget:
    id: UUID
    name: str
    media_type: str
    size: int


class Resolver(Protocol):
    """What the source knows about the archive, for the current page."""

    def page(self, target: str) -> PageTarget | None:
        """Page targeted by a link (`Note`, `folder/Note.md`, `Note%20abc.md`), without anchor."""
        ...

    def page_by_id(self, page_id: str) -> PageTarget | None:
        """Page targeted by its id, for a link to a page of this instance (`/p/<id>`, #782).
        None when the id is unknown or the writer may not read it (#715). Sources that know
        no instance link (imports) return None."""
        ...

    def file(self, target: str) -> FileTarget | None:
        """File of the archive targeted by an image, an embed or a link."""
        ...


@dataclass(slots=True)
class Options:
    origin: str
    # Obsidian and Joplin show a single line break as a line break.
    soft_break: Literal["space", "break"] = "space"
    obsidian: bool = False
    # Origins (`https://notes.example.org`) at which this instance is reached: a link to
    # `<origin>/p/<id>` is turned into a page link (#782). A relative `/p/<id>` is always
    # recognized; another site's `/p/<id>` stays a web link.
    page_url_bases: tuple[str, ...] = ()


@dataclass(slots=True)
class Outcome:
    doc: Node
    tags: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    imported_blocks: int = 0


# --- Helpers ------------------------------------------------------------------------------


def anchor_of(text: str) -> str:
    """Anchor of a heading, like `anchorOf` on the client (GitHub's rule)."""
    kept = (
        c
        for c in text.strip().lower()
        if c in " _-" or unicodedata.category(c)[0] in ("L", "N", "M")
    )
    return "".join(kept).replace(" ", "-")


def instance_page(href: str, bases: tuple[str, ...]) -> tuple[str, str | None] | None:
    """The page id (normalized) and optional anchor of a link to a page of this instance
    (`/p/<id>`, or `<base>/p/<id>`, each with an optional `#anchor`); None for any other
    link. Only this instance's own origins (`bases`) are recognized for absolute links, so a
    link to another site that uses `/p/<id>` stays a web link (#782)."""
    try:
        parts = urlsplit(href.strip())
    except ValueError:
        return None
    if (parts.scheme or parts.netloc) and f"{parts.scheme}://{parts.netloc}".lower() not in bases:
        # An absolute link to another site that happens to use `/p/<id>` stays a web link.
        return None
    if not parts.path.startswith("/p/"):
        return None
    raw = parts.path[len("/p/") :].strip("/").split("/", 1)[0]
    try:
        page_id = str(UUID(raw))
    except ValueError:
        return None
    anchor = unquote(parts.fragment) if parts.fragment else None
    return page_id, anchor or None


# Front matter read at most (#536): past it, it is kept as text, unread.
MAX_FRONT_MATTER = 64 * 1024


class _NoAliasLoader(yaml.SafeLoader):
    """YAML without anchors and aliases (#536): an alias repeats a value without its size
    showing in the source, and a few hundred bytes would expand to gigabytes."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()  # type: ignore[no-untyped-call]
            raise yaml.composer.ComposerError(None, None, "aliases are not read", event.start_mark)
        return super().compose_node(parent, index)


# The values without quotes that are not texts (#1219): YAML 1.2, as Obsidian and most tools
# read them. PyYAML reads YAML 1.1, where `NO` is a box, `12:30` is 750 and `01234` is 668.
_NoAliasLoader.yaml_implicit_resolvers = {}
for _tag, _pattern, _first in (
    ("null", r"~|null|Null|NULL|", ["~", "n", "N", ""]),
    ("bool", r"true|True|TRUE|false|False|FALSE", list("tTfF")),
    ("int", r"[-+]?(?:0|[1-9][0-9]*)", list("-+0123456789")),
    (
        "float",
        r"[-+]?(?:(?:0|[1-9][0-9]*)\.[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?"
        r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)",
        list("-+0123456789."),
    ),
    (
        "timestamp",
        r"\d{4}-\d\d-\d\d"
        r"(?:(?:[Tt]|[ \t]+)\d\d?:\d\d:\d\d(?:\.\d*)?(?:[ \t]*(?:Z|[-+]\d\d?(?::\d\d)?))?)?",
        list("0123456789"),
    ),
):
    _NoAliasLoader.add_implicit_resolver(
        f"tag:yaml.org,2002:{_tag}", re.compile(rf"(?:{_pattern})\Z"), _first
    )


_FRONT = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", re.S)


def split_front_matter(text: str) -> tuple[dict[str, Any] | None, str | None, str]:
    """YAML front matter: (values read, raw source, rest of the text). An unreadable front
    matter is given back as is (raw source, without values)."""
    match = _FRONT.match(text)
    if match is None:
        return None, None, text
    raw = match.group(1)
    rest = text[match.end() :]
    if len(raw) > MAX_FRONT_MATTER:
        return None, raw, rest
    try:
        data = yaml.load(raw, Loader=_NoAliasLoader)  # noqa: S506 - a SafeLoader
    except yaml.YAMLError, ValueError, OverflowError, RecursionError:
        # Not only what YAML refuses: a date that does not exist, a number too long…
        return None, raw, rest
    return (data if isinstance(data, dict) else None), raw, rest


_MEDIA = {
    "image": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif", ".bmp", ".ico"},
    "video": {".mp4", ".webm", ".mov", ".m4v", ".ogv", ".mkv"},
    "audio": {".mp3", ".wav", ".ogg", ".oga", ".m4a", ".flac", ".aac", ".opus"},
    "pdf": {".pdf"},
}


def media_block(file: FileTarget, alt: str = "") -> Node:
    """Block suited to the file's type (same rule as `mediaKindOf` on the client)."""
    mime = file.media_type
    name = file.name.lower()
    kind = "file"
    for candidate, suffixes in _MEDIA.items():
        if mime.startswith(f"{candidate}/") or any(name.endswith(s) for s in suffixes):
            kind = candidate
            break
    if mime == "application/pdf":
        kind = "pdf"
    attrs: dict[str, Any] = {
        "fileId": str(file.id),
        "name": file.name,
        "mime": mime,
        "size": file.size,
    }
    if kind == "image":
        attrs["alt"] = alt
    return {"type": kind, "attrs": attrs}


def text_node(text: str, marks: list[Node]) -> Node:
    node: Node = {"type": "text", "text": text}
    if marks:
        node["marks"] = [dict(m) for m in marks]
    return node


def paragraph(content: list[Node] | None = None) -> Node:
    return {"type": "paragraph", "content": content} if content else {"type": "paragraph"}


def imported(fmt: str, source: str, origin: str, label: str | None = None) -> Node:
    attrs: dict[str, Any] = {"format": fmt, "source": source, "origin": origin}
    if label:
        attrs["label"] = label
    return {"type": "importedBlock", "attrs": attrs}


# --- Inline rules: [[links]], ![[embeds]], ==highlight== ---------------------------------


# Longest `[[target|alias]]` looked for (#537): the closing `]]` is searched that far
# only, so that many `[[` without their end do not read the rest of the note each time.
MAX_WIKILINK = 1000


def _wikilink(state: StateInline, silent: bool) -> bool:
    start = state.pos
    embed = state.src.startswith("![[", start)
    if not embed and not state.src.startswith("[[", start):
        return False
    open_len = 3 if embed else 2
    end = state.src.find("]]", start + open_len, start + open_len + MAX_WIKILINK + 2)
    if end < 0:
        return False
    inner = state.src[start + open_len : end]
    if not inner or "\n" in inner or "[[" in inner:
        return False
    if not silent:
        token = state.push("wikilink", "", 0)
        target, _, alias = inner.partition("|")
        token.meta = {"target": target.strip(), "alias": alias.strip(), "embed": embed}
        token.content = state.src[start : end + 2]
    state.pos = end + 2
    return True


def _highlight(state: StateInline, silent: bool) -> bool:
    start = state.pos
    if not state.src.startswith("==", start) or state.src.startswith("===", start):
        return False
    end = state.src.find("==", start + 2)
    if end < 0:
        return False
    inner = state.src[start + 2 : end]
    if not inner or inner[0].isspace() or inner[-1].isspace() or "\n" in inner:
        return False
    if not silent:
        token = state.push("highlight", "mark", 0)
        token.content = inner
    state.pos = end + 2
    return True


def _parser() -> MarkdownIt:
    md = (
        MarkdownIt("commonmark", {"html": True, "linkify": False})
        .enable(["table", "strikethrough"])
        .use(footnote_plugin)
        .use(dollarmath_plugin, double_inline=True, allow_space=False, allow_digits=False)
    )
    md.inline.ruler.before("link", "trameo_wikilink", _wikilink)
    md.inline.ruler.before("emphasis", "trameo_highlight", _highlight)
    return md


_PARSER = _parser()

# --- Callouts, tasks, statuses ------------------------------------------------------------

_CALLOUT = re.compile(r"^\[!([A-Za-z][\w-]*)\]([+-]?)[ \t]*(.*)$")
CALLOUT_TONES = {
    "note": "info",
    "info": "info",
    "todo": "info",
    "abstract": "info",
    "summary": "info",
    "tldr": "info",
    "tip": "tip",
    "hint": "tip",
    "important": "important",
    "success": "success",
    "check": "success",
    "done": "success",
    "question": "question",
    "help": "question",
    "faq": "question",
    "warning": "warning",
    "attention": "warning",
    # "CAUTION" is the danger of GitHub alerts, and what Trameo exports.
    "caution": "danger",
    "danger": "danger",
    "error": "danger",
    "failure": "danger",
    "fail": "danger",
    "missing": "danger",
    "bug": "bug",
    "example": "example",
    "quote": "quote",
    "cite": "quote",
}
_TASK = re.compile(r"^\[(.)\][ \t]+")
_DUE = re.compile(r"📅[ \t]*(\d{4}-\d{2}-\d{2})")
_TAG = re.compile(r"(?<![\w#&/])#([^\W\d_][\w/-]*|\d+[^\W\d][\w/-]*)", re.U)
_INLINE_TAG = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*?(/?)>")
_MARK_TAGS = {
    "u": "underline",
    "ins": "underline",
    "sup": "superscript",
    "sub": "subscript",
    "mark": "highlight",
    "s": "strike",
    "del": "strike",
    "strike": "strike",
    "b": "bold",
    "strong": "bold",
    "i": "italic",
    "em": "italic",
    "code": "code",
}
_SUMMARY = re.compile(r"<summary\b[^<>]*>", re.I)
_SUMMARY_END = re.compile(r"</summary>", re.I)
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_ATTR_HREF = re.compile(r"""\bhref\s*=\s*["']([^"']*)["']""", re.I)
_ATTR_SRC = re.compile(r"""\bsrc\s*=\s*["']([^"']*)["']""", re.I)
_ATTR_ALT = re.compile(r"""\balt\s*=\s*["']([^"']*)["']""", re.I)


def _mark(name: str, attrs: dict[str, Any] | None = None) -> Node:
    mark: Node = {"type": name}
    if attrs:
        mark["attrs"] = attrs
    return mark


# --- Conversion ---------------------------------------------------------------------------

# A note, or the address of a link, is written once and used anywhere: characters the copies
# may add to a page, beyond as many as its text.
MAX_COPIED = 5_000_000
# What a mark, such as bold, counts for on each piece of text.
_MARK_SIZE = 20


class _TooManyCopies(Exception):
    pass


class _Converter:
    def __init__(self, resolver: Resolver, options: Options) -> None:
        self.resolver = resolver
        self.options = options
        self.out = Outcome({"type": "doc", "content": []})
        self._tags_seen: set[str] = set()
        self.footnotes: dict[int, str] = {}
        self.lines: list[str] = []
        self.nesting = 0
        # Characters that may still be converted again, inside HTML elements (each level of
        # nesting reads its content again); shared with the converters of these elements.
        self.budget = [0]
        self.html_ends: dict[tuple[int, str], dict[int, int]] = {}
        # Characters that may still be copied, shared in the same way.
        self.copies = [0]

    # Entry points ------------------------------------------------------------------------

    def document(self, text: str) -> Outcome:
        if self.nesting:
            return self._document(text)
        self.budget[0] = 100_000 + 3 * len(text)
        self.copies[0] = MAX_COPIED + 3 * len(text)
        try:
            return self._document(text)
        except _TooManyCopies:
            return self._raw(text)

    def copy(self, *texts: str, marks: int = 0) -> None:
        """To be called with what a page repeats of its text, before writing it again."""
        self.copies[0] -= sum(map(len, texts)) + marks * _MARK_SIZE
        if self.copies[0] < 0:
            raise _TooManyCopies

    def _document(self, text: str) -> Outcome:
        if len(text) > MAX_TEXT:
            return self._raw(text)
        self.lines = text.split("\n")
        tokens = _PARSER.parse(text, {})
        # A block takes one to three tokens.
        if len(tokens) > 3 * MAX_BLOCKS:
            return self._raw(text)
        self._collect_footnotes(tokens)
        content = self.blocks(tokens, 0, len(tokens))
        if self.nesting == 0 and _too_many_blocks(content):
            return self._raw(text)
        if self.options.obsidian:
            content = obsidian_block_ids(content)
        self.out.doc["content"] = content or [paragraph()]
        if self.options.obsidian:
            self._collect_tags(tokens)
        return self.out

    def _raw(self, text: str) -> Outcome:
        self.out = Outcome({"type": "doc", "content": []})
        if not self.nesting:
            self.copies[0] = MAX_COPIED
        self.warn(tr("Page too long to convert: kept as raw Markdown"))
        self.out.doc["content"] = [self.imported("markdown", text)]
        return self.out

    def warn(self, message: str) -> None:
        self.copy(message)
        self.out.warnings.append(message)

    def imported(self, fmt: str, source: str, label: str | None = None) -> Node:
        self.out.imported_blocks += 1
        return imported(fmt, source, self.options.origin, label)

    # Blocs ------------------------------------------------------------------------------

    def blocks(self, tokens: list[Token], start: int, end: int) -> list[Node]:
        out: list[Node] = []
        i = start
        while i < end:
            token = tokens[i]
            kind = token.type
            if kind.endswith("_open") and kind != "footnote_block_open":
                close = self._close(tokens, i, end)
                out.extend(self._container(tokens, i, close))
                i = close + 1
                continue
            if kind == "footnote_block_open":
                i = self._close(tokens, i, end) + 1
                continue
            if kind == "fence":
                out.append(self._fence(token))
            elif kind == "code_block":
                out.append(self._code(token.content, None, None))
            elif kind == "hr":
                out.append({"type": "horizontalRule"})
            elif kind in ("math_block", "math_block_label"):
                out.append({"type": "mathBlock", "attrs": {"latex": token.content.strip()}})
            elif kind == "html_block":
                consumed, nodes = self._html_block(tokens, i, end)
                out.extend(nodes)
                i += consumed
                continue
            elif kind == "inline":
                out.extend(self._paragraphs(token))
            i += 1
        return out

    @staticmethod
    def _close(tokens: list[Token], start: int, end: int) -> int:
        """Index of the token closing the container opened at `start`."""
        level = tokens[start].level
        closing = tokens[start].type.removesuffix("_open") + "_close"
        for j in range(start + 1, end):
            if tokens[j].type == closing and tokens[j].level == level:
                return j
        return end - 1

    def _container(self, tokens: list[Token], start: int, close: int) -> list[Node]:
        token = tokens[start]
        kind = token.type.removesuffix("_open")
        inner = (start + 1, close)
        if kind == "paragraph":
            return [
                n
                for i in range(*inner)
                if tokens[i].type == "inline"
                for n in self._paragraphs(tokens[i])
            ]
        if kind == "heading":
            level = min(max(int(token.tag[1:]), 1), 6)
            nodes: list[Node] = []
            for i in range(*inner):
                if tokens[i].type == "inline":
                    content, blocks = self._split_inline(tokens[i].children or [])
                    heading: Node = {"type": "heading", "attrs": {"level": level}}
                    if content:
                        heading["content"] = content
                    nodes.append(heading)
                    nodes.extend(blocks)
            return nodes
        if kind == "blockquote":
            return [self._blockquote(tokens, *inner)]
        if kind in ("bullet_list", "ordered_list"):
            return [self._list(tokens, start, close)]
        if kind == "table":
            return [self._table(tokens, *inner)]
        # Unknown container: keep its content.
        return self.blocks(tokens, *inner)

    def _paragraphs(self, token: Token) -> list[Node]:
        children = token.children or []
        if _only_html(children):
            return [self.imported("html", token.content)]
        content, blocks = self._split_inline(children)
        return blocks if not content else [paragraph(content), *blocks]

    def _split_inline(self, children: list[Token]) -> tuple[list[Node], list[Node]]:
        """Inline content, and the blocks met (images, files). The text that follows a block
        becomes a paragraph placed after it, in `blocks`."""
        segments = _Inline(self).convert(children)
        first: list[Node] = []
        blocks: list[Node] = []
        current = first
        in_first = True
        for segment in segments:
            if segment.get("type") in _BLOCK_SEGMENTS:
                if not in_first and _has_text(current):
                    blocks.append(paragraph(_trim(current)))
                blocks.append(segment)
                current = []
                in_first = False
            else:
                current.append(segment)
        if not in_first and _has_text(current):
            blocks.append(paragraph(_trim(current)))
        return (_trim(first) if _has_text(first) else []), blocks

    def _fence(self, token: Token) -> Node:
        info = token.info.strip()
        language = info.split(maxsplit=1)[0] if info else ""
        title_match = re.search(r'title="((?:[^"\\]|\\.)*)"', info)
        title = re.sub(r"\\(.)", r"\1", title_match.group(1)) if title_match else None
        code = token.content[:-1] if token.content.endswith("\n") else token.content
        if language.lower() in ("math", "latex") and self.options.obsidian:
            return {"type": "mathBlock", "attrs": {"latex": code.strip()}}
        return self._code(code, language or None, title)

    @staticmethod
    def _code(code: str, language: str | None, title: str | None) -> Node:
        code = code[:-1] if code.endswith("\n") else code
        attrs: dict[str, Any] = {"language": language}
        if title:
            attrs["title"] = title
        node: Node = {"type": "codeBlock", "attrs": attrs}
        if code:
            node["content"] = [{"type": "text", "text": code}]
        return node

    def _blockquote(self, tokens: list[Token], start: int, end: int) -> Node:
        callout = self._callout_header(tokens, start, end)
        content = self.blocks(tokens, start, end) or [paragraph()]
        if callout is None:
            return {"type": "blockquote", "content": content}
        tone, title, fold = callout
        attrs: dict[str, Any] = {"tone": tone}
        if title:
            attrs["title"] = title
        if fold:
            attrs["fold"] = fold
        return {"type": "callout", "attrs": attrs, "content": content}

    def _callout_header(
        self, tokens: list[Token], start: int, end: int
    ) -> tuple[str, str | None, str | None] | None:
        """`> [!type]+- Title`: reads and removes the callout's header (Obsidian, GitHub)."""
        inline = next((tokens[i] for i in range(start, end) if tokens[i].type == "inline"), None)
        if inline is None or not inline.children or inline.children[0].type != "text":
            return None
        first = inline.children[0]
        match = _CALLOUT.match(first.content)
        if match is None:
            return None
        kind, fold_mark, title = match.group(1).lower(), match.group(2), match.group(3)
        tone = CALLOUT_TONES.get(kind, "info")
        # The rest of the first line (marks included) is part of the title.
        extra: list[str] = []
        rest = len(inline.children)
        for index, child in enumerate(inline.children[1:], 1):
            if child.type in ("softbreak", "hardbreak"):
                rest = index + 1
                break
            extra.append(child.content)
        inline.children = inline.children[rest:]
        title = (title + "".join(extra)).strip()
        if kind not in CALLOUT_TONES and not title:
            title = kind.capitalize()
        fold = {"-": "closed", "+": "open"}.get(fold_mark)
        return tone, title or None, fold

    def _list(self, tokens: list[Token], start: int, close: int) -> Node:
        ordered = tokens[start].type == "ordered_list_open"
        items: list[tuple[int, int]] = []
        i = start + 1
        while i < close:
            if tokens[i].type == "list_item_open":
                item_close = self._close(tokens, i, close)
                items.append((i + 1, item_close))
                i = item_close + 1
            else:
                i += 1
        tasks = [self._task_marker(tokens, s, e) for s, e in items]
        if not ordered and tasks and tasks[0] is not None:
            return {
                "type": "taskList",
                "content": [
                    self._task_item(tokens, s, e, m) for (s, e), m in zip(items, tasks, strict=True)
                ],
            }
        list_items = [
            {"type": "listItem", "content": _item_body(self.blocks(tokens, s, e))} for s, e in items
        ]
        if ordered:
            start_attr = tokens[start].attrs.get("start", 1)
            try:
                first = int(start_attr)
            except TypeError, ValueError:
                first = 1
            return {"type": "orderedList", "attrs": {"start": first}, "content": list_items}
        return {"type": "bulletList", "content": list_items}

    @staticmethod
    def _task_marker(tokens: list[Token], start: int, end: int) -> str | None:
        for i in range(start, end):
            if tokens[i].type == "inline":
                children = tokens[i].children or []
                if children and children[0].type == "text":
                    match = _TASK.match(children[0].content)
                    if match is None and children[0].content in ("[ ]", "[x]", "[X]"):
                        return children[0].content[1]
                    return match.group(1) if match else None
                return None
            if tokens[i].type not in ("paragraph_open",):
                return None
        return None

    def _task_item(self, tokens: list[Token], start: int, end: int, marker: str | None) -> Node:
        attrs: dict[str, Any] = {"checked": False}
        for i in range(start, end):
            if tokens[i].type == "inline":
                children = tokens[i].children or []
                if marker is not None and children and children[0].type == "text":
                    children[0].content = _TASK.sub("", children[0].content, count=1)
                    if children[0].content in ("[ ]", "[x]", "[X]"):
                        children[0].content = ""
                for child in children:
                    if child.type == "text":
                        due = _DUE.search(child.content)
                        if due:
                            attrs["due"] = due.group(1)
                            before = child.content[: due.start()].rstrip(" \t")
                            child.content = before + child.content[due.end() :]
                break
        if marker in ("x", "X"):
            attrs["checked"] = True
        elif marker == "/":
            attrs["status"] = "doing"
        elif marker == "-":
            attrs["status"] = "cancelled"
        elif marker not in (None, " "):
            attrs["status"] = marker
        return {
            "type": "taskItem",
            "attrs": attrs,
            "content": _item_body(self.blocks(tokens, start, end)),
        }

    def _table(self, tokens: list[Token], start: int, end: int) -> Node:
        rows: list[Node] = []
        i = start
        while i < end:
            if tokens[i].type == "tr_open":
                close = self._close(tokens, i, end)
                cells: list[Node] = []
                for j in range(i + 1, close):
                    cell_token = tokens[j]
                    if cell_token.type in ("th_open", "td_open"):
                        inline = tokens[j + 1] if tokens[j + 1].type == "inline" else None
                        content, blocks = self._split_inline(
                            inline.children or [] if inline else []
                        )
                        body = ([paragraph(content)] if content else [paragraph()]) + blocks
                        cells.append(
                            {
                                "type": "tableHeader"
                                if cell_token.type == "th_open"
                                else "tableCell",
                                "attrs": {"colspan": 1, "rowspan": 1},
                                "content": body,
                            }
                        )
                rows.append({"type": "tableRow", "content": cells or [_empty_cell()]})
                i = close + 1
            else:
                i += 1
        return {
            "type": "table",
            "content": rows or [{"type": "tableRow", "content": [_empty_cell()]}],
        }

    # HTML -------------------------------------------------------------------------------

    def _html_block(self, tokens: list[Token], start: int, end: int) -> tuple[int, list[Node]]:
        """HTML block: `<aside>` (Notion) and `<details>` (Joplin, Trameo) are converted;
        the rest becomes an imported block. Returns (tokens consumed, blocks)."""
        raw = tokens[start].content
        lowered = raw.lstrip().lower()
        for tag in ("aside", "details"):
            if lowered.startswith(f"<{tag}"):
                consumed, source = self._gather_html(tokens, start, end, tag)
                if source is not None:
                    return consumed, [
                        self._aside(source) if tag == "aside" else self._details(source)
                    ]
        return 1, [self.imported("html", raw.rstrip("\n"))]

    def _gather_html(
        self, tokens: list[Token], start: int, end: int, tag: str
    ) -> tuple[int, str | None]:
        """Source of an HTML element that may span several Markdown blocks (the content of
        a `<details>` is Markdown): read again from the original lines."""
        if (end, tag) not in self.html_ends:
            self.html_ends[end, tag] = self._html_ends(tokens, start, end, tag)
        last = self.html_ends[end, tag].get(start)
        if last is None or self.nesting >= MAX_NESTING:
            return 1, None
        if last == start:
            return 1, self._within_budget(tokens[start].content)
        lines, ending = tokens[start].map, tokens[last].map
        if lines is None or ending is None or tokens[start].level > 0:
            return 1, None
        source = self._within_budget("\n".join(self.lines[lines[0] : ending[1]]))
        return (last - start + 1 if source is not None else 1), source

    def _within_budget(self, source: str) -> str | None:
        """`source` when it may still be converted; None once the budget is used up."""
        if len(source) > self.budget[0]:
            return None
        self.budget[0] -= len(source)
        return source

    def _html_ends(self, tokens: list[Token], start: int, end: int, tag: str) -> dict[int, int]:
        """The HTML block that closes the element each one opens, found in a single pass."""
        ends: dict[int, int] = {}
        opened: list[tuple[int, int]] = []
        depth = 0
        for j in range(start, end):
            if tokens[j].type != "html_block":
                continue
            opened.append((j, depth))
            lowered = tokens[j].content.lower()
            depth += lowered.count(f"<{tag}") - lowered.count(f"</{tag}>")
            while opened and depth <= opened[-1][1]:
                ends[opened.pop()[0]] = j
        return ends

    def _aside(self, source: str) -> Node:
        inner = re.sub(r"^\s*<aside[^>]*>|</aside>\s*$", "", source.strip(), flags=re.I).strip()
        icon = None
        first = inner[:2].strip()
        if first and unicodedata.category(first[0]) in ("So", "Sk"):
            icon = _first_grapheme(inner)
            inner = inner[len(icon) :].strip()
        content = self._sub(inner)
        attrs: dict[str, Any] = {"tone": "info"}
        if icon:
            attrs["icon"] = icon
        return {"type": "callout", "attrs": attrs, "content": content.doc["content"]}

    def _details(self, source: str) -> Node:
        summary, inner = "", source
        opening = _SUMMARY.search(source)
        closing = _SUMMARY_END.search(source, opening.end()) if opening else None
        if opening and closing:
            summary = source[opening.end() : closing.start()].strip()
            inner = source[closing.end() :]
        inner = re.sub(r"^\s*(<details[^>]*>)?", "", inner, flags=re.I)
        inner = re.sub(r"</details>\s*$", "", inner.strip(), flags=re.I).strip()
        summary_doc = self._sub(summary)
        summary_content: list[Node] = next(
            (n.get("content", []) for n in summary_doc.doc["content"] if n["type"] == "paragraph"),
            [],
        )
        body = self._sub(inner)
        node: Node = {"type": "detailsSummary"}
        if summary_content:
            node["content"] = [n for n in summary_content if n["type"] == "text"]
        return {
            "type": "details",
            "content": [node, {"type": "detailsContent", "content": body.doc["content"]}],
        }

    def _sub(self, text: str) -> Outcome:
        """Markdown held in an HTML element, converted with the same settings."""
        sub = _Converter(self.resolver, self.options)
        sub.nesting = self.nesting + 1
        sub.budget = self.budget
        sub.copies = self.copies
        sub.footnotes = self.footnotes
        outcome = sub.document(text)
        self._absorb(outcome)
        return outcome

    def _absorb(self, other: Outcome) -> None:
        self.out.warnings.extend(other.warnings)
        self.out.imported_blocks += other.imported_blocks
        for tag in other.tags:
            if tag not in self._tags_seen:
                self._tags_seen.add(tag)
                self.out.tags.append(tag)

    # Footnotes and tags ------------------------------------------------------------------

    def _collect_footnotes(self, tokens: list[Token]) -> None:
        current: int | None = None
        parts: list[str] = []
        for token in tokens:
            if token.type == "footnote_open":
                current = int(token.meta.get("id", 0))
                parts = []
            elif token.type == "footnote_close" and current is not None:
                self.footnotes[current] = "\n".join(p for p in parts if p).strip()
                current = None
            elif current is not None and token.type == "inline":
                parts.append(_plain(token.children or []))

    def _collect_tags(self, tokens: list[Token]) -> None:
        for token in tokens:
            for child in token.children or []:
                if child.type == "text":
                    for match in _TAG.finditer(child.content):
                        tag = match.group(1).rstrip("/")
                        if tag and tag not in self._tags_seen:
                            self._tags_seen.add(tag)
                            self.out.tags.append(tag)


_BLOCK_SEGMENTS = {"image", "video", "audio", "pdf", "file", "importedBlock", "mathBlock"}


def _has_text(nodes: list[Node]) -> bool:
    return any(n["type"] != "text" or n["text"].strip() for n in nodes)


def _trim(nodes: list[Node]) -> list[Node]:
    """Removes spaces and line breaks at the start and end of a paragraph."""

    def blank(node: Node) -> bool:
        return node["type"] == "hardBreak" or (node["type"] == "text" and not node["text"].strip())

    start, end = 0, len(nodes)
    while start < end and blank(nodes[start]):
        start += 1
    while end > start and blank(nodes[end - 1]):
        end -= 1
    nodes = [dict(n) for n in nodes[start:end]]
    if nodes and nodes[0]["type"] == "text":
        nodes[0]["text"] = nodes[0]["text"].lstrip()
    if nodes and nodes[-1]["type"] == "text":
        nodes[-1]["text"] = nodes[-1]["text"].rstrip()
    return [n for n in nodes if n["type"] != "text" or n["text"]]


def _too_many_blocks(nodes: list[Node]) -> bool:
    count = 0
    stack = [nodes]
    while stack:
        for node in stack.pop():
            if node["type"] != "text":
                count += 1
                if children := node.get("content"):
                    stack.append(children)
        if count > MAX_BLOCKS:
            return True
    return False


def _item_body(blocks: list[Node]) -> list[Node]:
    """A list item starts with a paragraph (TipTap's schema)."""
    if not blocks or blocks[0]["type"] != "paragraph":
        return [paragraph(), *blocks]
    return blocks


def _empty_cell() -> Node:
    return {"type": "tableCell", "attrs": {"colspan": 1, "rowspan": 1}, "content": [paragraph()]}


def _only_html(children: list[Token]) -> bool:
    """Paragraph made only of HTML that is not formatting (`<video>`…)."""
    tags = [c for c in children if c.type == "html_inline"]
    if not tags:
        return False
    for child in children:
        if child.type == "html_inline":
            continue
        if child.type in ("softbreak", "hardbreak") or (
            child.type == "text" and not child.content.strip()
        ):
            continue
        return False
    names = {
        m.group(2).lower()
        for t in tags
        if (m := _INLINE_TAG.fullmatch(t.content.strip())) is not None
    }
    return not names or not names <= {*_MARK_TAGS, "br", "span"}


def _plain(children: list[Token]) -> str:
    out: list[str] = []
    for child in children:
        if child.type in ("text", "code_inline", "math_inline", "math_inline_double"):
            out.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            out.append("\n")
        elif child.type == "wikilink":
            out.append(child.meta.get("alias") or child.meta.get("target", ""))
        elif child.type == "highlight":
            out.append(child.content)
        elif child.type == "image":
            out.append(_plain(child.children or []))
    return "".join(out)


def _first_grapheme(text: str) -> str:
    """First visible character, composed emoji included (selectors, ZWJ, skin tones)."""
    out = text[0]
    i = 1
    while i < len(text):
        c = text[i]
        if c == "‍" and i + 1 < len(text):
            out += c + text[i + 1]
            i += 2
            continue
        if (
            unicodedata.category(c) in ("Mn", "Me", "Cf")
            or "\U0001f3fb" <= c <= "\U0001f3ff"
            or c == "️"
        ):
            out += c
            i += 1
            continue
        break
    return out


# A mark, and the one of the same type it is opened inside.
type _Open = tuple[Node, _Open | None]


class _Inline:
    """Inline content of a block: text, marks, links, inline nodes, and blocks (images,
    files) that will cut the paragraph."""

    def __init__(self, converter: _Converter) -> None:
        self.c = converter
        # Open marks by type, in opening order. A type opened again inside itself (HTML)
        # adds nothing to the text: only its last mark counts, over the ones it hides.
        self.open: dict[str, _Open] = {}
        self.out: list[Node] = []
        self.links: list[tuple[str, int, dict[str, _Open], tuple[str, str | None] | None]] = []

    @property
    def marks(self) -> list[Node]:
        return [mark for mark, _ in self.open.values()]

    def _push(self, mark: Node) -> None:
        self.open[mark["type"]] = (mark, self.open.get(mark["type"]))

    def convert(self, children: list[Token]) -> list[Node]:
        for child in children:
            self.token(child)
        return self.out

    def text(self, value: str) -> None:
        if value:
            self._copy_marks()
            self.out.append(text_node(value, self.marks))

    def _copy_marks(self) -> None:
        """Each piece of text carries its marks, and the address of its link."""
        self.c.copy(marks=len(self.marks))
        for mark in self.marks:
            if mark["type"] == "link":
                self.c.copy(mark["attrs"]["href"])

    def token(self, token: Token) -> None:
        handle = _INLINE_HANDLERS.get(token.type)
        if handle is None:
            self.text(token.content)
        else:
            handle(self, token)

    def _softbreak(self, token: Token) -> None:
        if self.c.options.soft_break == "break":
            self.out.append({"type": "hardBreak"})
        else:
            self.text(" ")

    def _code(self, token: Token) -> None:
        self._copy_marks()
        self.out.append(text_node(token.content, [*self.marks, _mark("code")]))

    def _open_mark(self, token: Token) -> None:
        self._push(_mark(_MARK_OF[token.type.removesuffix("_open")]))

    def _close_mark(self, token: Token) -> None:
        self._pop(_MARK_OF[token.type.removesuffix("_close")])

    def _highlight(self, token: Token) -> None:
        self._push(_mark("highlight", {"color": "yellow"}))
        inner = _PARSER.parseInline(token.content, {})
        for t in inner[0].children or [] if inner else []:
            self.token(t)
        self._pop("highlight")

    def _math(self, token: Token) -> None:
        self.out.append({"type": "mathInline", "attrs": {"latex": token.content.strip()}})

    def _footnote(self, token: Token) -> None:
        note = self.c.footnotes.get(int(token.meta.get("id", 0)), "")
        self.c.copy(note)
        self.out.append({"type": "footnote", "attrs": {"note": note}})

    def _open_link(self, token: Token) -> None:
        href = str(token.attrs.get("href", ""))
        inst = instance_page(href, self.c.options.page_url_bases)
        self.links.append((href, len(self.out), dict(self.open), inst))
        # A link to a page of this instance is resolved on close (page link, #782): no web
        # link mark meanwhile.
        if inst is None and (_SCHEME.match(href) or href.startswith("#")):
            self._push(_mark("link", {"href": href}))

    def _pop(self, name: str) -> None:
        found = self.open.pop(name, None)
        if found is not None and found[1] is not None:
            self.open[name] = found[1]

    def _close_link(self) -> None:
        if not self.links:
            return
        href, start, marks, inst = self.links.pop()
        label = "".join(n.get("text", "") for n in self.out[start:] if n["type"] == "text")
        if inst is not None:
            page_id, anchor = inst
            target = self.c.resolver.page_by_id(page_id)
            if target is not None:
                del self.out[start:]
                self.c.copy(target.title, anchor or "")
                self.out.append(_page_link(target, anchor, label))
            else:
                # A link to a page of this instance that cannot be resolved: an unknown page,
                # or one the writer may not read (its title is never revealed, #715). Kept as
                # a web link (so it still opens inside Trameo) and reported, never dropped.
                self._web_link(start, href)
                self.c.warn(
                    tr(
                        "Link to a page that is unknown or that you may not read: {target}",
                        target=href,
                    )
                )
            return
        if _SCHEME.match(href) or href.startswith("#"):
            self._pop("link")
            return
        self.open = marks
        path, _, anchor = href.partition("#")
        target = self.c.resolver.page(path) if path else None
        if target is not None:
            del self.out[start:]
            self.c.copy(target.title, anchor)
            self.out.append(_page_link(target, anchor or None, label))
            return
        file = self.c.resolver.file(path) if path else None
        if file is not None:
            del self.out[start:]
            self.c.copy(file.name)
            self.out.append(media_block(file, label))
            return
        if path:
            self.c.warn(tr("Link not found: {target}", target=href))

    def _web_link(self, start: int, href: str) -> None:
        """Marks the text written since `start` as a web link, adding the address as text
        when there is no label to carry it."""
        mark = _mark("link", {"href": href})
        marked = False
        for node in self.out[start:]:
            if node.get("type") == "text":
                self.c.copy(href)
                node["marks"] = [*node.get("marks", []), dict(mark)]
                marked = True
        if not marked:
            self.out.append(text_node(href, [mark]))

    def _image(self, token: Token) -> None:
        src = str(token.attrs.get("src", ""))
        alt = _plain(token.children or [])
        self.c.copy(src)
        if _SCHEME.match(src) and not src.lower().startswith("file:"):
            source = f"![{alt}]({src})"
            self.out.append(self.c.imported("markdown", source, tr("Online image")))
            return
        file = self.c.resolver.file(src)
        if file is None:
            self.c.warn(tr("Image not found in the archive: {name}", name=src))
            self.text(tr("[missing image: {name}]", name=alt or src))
            return
        self.c.copy(file.name)
        self.out.append(media_block(file, alt))

    def _wikilink(self, token: Token) -> None:
        target: str = token.meta["target"]
        alias: str = token.meta["alias"]
        name, _, anchor = target.partition("#")
        if token.meta["embed"]:
            file = self.c.resolver.file(name)
            if file is not None:
                self.c.copy(file.name)
                self.out.append(media_block(file, alias))
                return
        page = self.c.resolver.page(name) if name else None
        if page is not None:
            heading = None
            if anchor.startswith("^"):
                # Obsidian block id (`^id`), kept as the block's identifier (#37).
                heading = anchor[1:] if _BLOCK_ID.fullmatch(anchor[1:]) else None
            elif anchor:
                heading = anchor_of(anchor.split("#")[-1])
            self.c.copy(page.title)
            self.out.append(_page_link(page, heading, alias))
            return
        if not name and anchor:
            # [[#Heading]]: link to a heading of the same page.
            self.text(alias or anchor)
            return
        self.c.warn(tr("Link not found: {target}", target=f"[[{target}]]"))
        self.text(token.content)

    def _html(self, raw: str) -> None:
        match = _INLINE_TAG.fullmatch(raw.strip())
        if match is None:
            # Comment or fragment: kept as text.
            self.text(raw)
            return
        closing, name, self_closing = match.group(1) == "/", match.group(2).lower(), match.group(3)
        if name == "br":
            self.out.append({"type": "hardBreak"})
            return
        if name == "a":
            href = _ATTR_HREF.search(raw)
            if closing:
                self._pop("link")
            elif href is not None:
                self._push(_mark("link", {"href": href.group(1)}))
            return
        if name == "img" and not closing:
            src = _ATTR_SRC.search(raw)
            alt = _ATTR_ALT.search(raw)
            file = self.c.resolver.file(src.group(1)) if src else None
            if file is not None:
                self.c.copy(file.name)
                self.out.append(media_block(file, alt.group(1) if alt else ""))
            else:
                self.out.append(self.c.imported("html", raw.strip()))
            return
        mark = _MARK_TAGS.get(name)
        if mark is None:
            if name not in ("span", "font", "small", "big", "kbd"):
                # Tag without an equivalent: kept as is in the text.
                self.text(raw)
            return
        if self_closing:
            return
        if closing:
            self._pop(mark)
        else:
            self._push(_mark(mark, {"color": "yellow"} if mark == "highlight" else None))


# Obsidian block id: `^id` at the end of a block, or alone on the line after it (#37).
_MARK_OF = {"em": "italic", "strong": "bold", "s": "strike"}

# What each inline token of markdown-it becomes (#568); any other keeps its text.
_INLINE_HANDLERS: dict[str, Callable[[_Inline, Token], None]] = {
    "text": lambda inline, token: inline.text(token.content),
    "softbreak": _Inline._softbreak,
    "hardbreak": lambda inline, token: inline.out.append({"type": "hardBreak"}),
    "code_inline": _Inline._code,
    "em_open": _Inline._open_mark,
    "strong_open": _Inline._open_mark,
    "s_open": _Inline._open_mark,
    "em_close": _Inline._close_mark,
    "strong_close": _Inline._close_mark,
    "s_close": _Inline._close_mark,
    "highlight": _Inline._highlight,
    "math_inline": _Inline._math,
    "math_inline_double": _Inline._math,
    "footnote_ref": _Inline._footnote,
    "link_open": _Inline._open_link,
    "link_close": lambda inline, token: inline._close_link(),
    "image": _Inline._image,
    "wikilink": _Inline._wikilink,
    "html_inline": lambda inline, token: inline._html(token.content),
}


_BLOCK_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
_TRAILING_ID = re.compile(r"(?:^|[ \t])\^([A-Za-z0-9-]{1,64})[ \t]*$")


def _block_marker(node: Node) -> tuple[Node, str] | None:
    """The block without its trailing `^id`, and the id; None without one."""
    content = node.get("content")
    if node.get("type") not in ("paragraph", "heading") or not content:
        return None
    last = content[-1]
    if last.get("type") != "text":
        return None
    match = _TRAILING_ID.search(last.get("text", ""))
    if match is None:
        return None
    text = last["text"][: match.start()].rstrip()
    rest = [*content[:-1], {**last, "text": text}] if text else list(content[:-1])
    # `text` then `^id` on the next line: the line break goes too.
    while rest and (
        rest[-1].get("type") == "hardBreak"
        or (rest[-1].get("type") == "text" and not rest[-1].get("text", "").strip())
    ):
        rest.pop()
    if rest:
        return {**node, "content": rest}, match.group(1)
    return {k: v for k, v in node.items() if k != "content"}, match.group(1)


def obsidian_block_ids(nodes: list[Node]) -> list[Node]:
    """Obsidian block ids (`text ^id`, or `^id` alone after a list, a table, a quote…)
    become the `blockId` of the block, so that `[[Page#^id]]` reaches it (#37)."""
    out: list[Node] = []
    for node in nodes:
        children = node.get("content")
        if isinstance(children, list) and node.get("type") not in ("paragraph", "heading"):
            node = {**node, "content": obsidian_block_ids(children)}
        found = _block_marker(node)
        if found is not None:
            stripped, block_id = found
            if "content" not in stripped and out:
                # `^id` alone: the id of the block before it.
                previous = out[-1]
                out[-1] = {**previous, "attrs": {**previous.get("attrs", {}), "blockId": block_id}}
                continue
            node = {**stripped, "attrs": {**stripped.get("attrs", {}), "blockId": block_id}}
        out.append(node)
    return out


def _page_link(target: PageTarget, anchor: str | None, label: str) -> Node:
    attrs: dict[str, Any] = {"pageId": str(target.page_id), "title": target.title}
    if anchor:
        attrs["anchor"] = anchor
    if label and label.strip() and label.strip() != target.title:
        attrs["label"] = label.strip()
    return {"type": "pageLink", "attrs": attrs}


def convert(text: str, resolver: Resolver, options: Options) -> Outcome:
    """Converts the Markdown of a page (without its YAML front matter)."""
    return _Converter(resolver, options).document(text)
