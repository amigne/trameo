"""Core blocks: mirror of `packages/blocks-core`."""

import re
import unicodedata
from datetime import date
from typing import Any, Protocol

from trameo.blocks.content import Node
from trameo.blocks.files import export_path, file_id
from trameo.blocks.markdown import escape_line_start, escape_markdown
from trameo.blocks.registry import (
    Attrs,
    BlockConverter,
    BlockModule,
    MarkConverter,
    MarkdownContext,
)
from trameo.core.i18n import tr

CALLOUT_ALERTS = {
    "info": "NOTE",
    "tip": "TIP",
    "important": "IMPORTANT",
    "warning": "WARNING",
    "danger": "CAUTION",
    "success": "SUCCESS",
    "question": "QUESTION",
    "bug": "BUG",
    "example": "EXAMPLE",
    "quote": "QUOTE",
}


def attr_of(node: Node, name: str, fallback: Any) -> Any:
    value = (node.get("attrs") or {}).get(name)
    return fallback if value is None else value


def int_of(value: Any, fallback: int) -> int:
    """Truncated integer, or `fallback` if the value is not a number (like `intAttr`)."""
    if isinstance(value, bool):
        return fallback
    try:
        number = float(value)
    except TypeError, ValueError:
        return fallback
    return int(number) if number == number and abs(number) != float("inf") else fallback


def _item_body(item: Node, ctx: MarkdownContext) -> str:
    return ctx.blocks(item.get("content"), "\n")


def _items(node: Node) -> list[Node]:
    return list(node.get("content") or [])


def _paragraph(node: Node, ctx: MarkdownContext) -> str:
    return escape_line_start(ctx.inline(node))


def _heading(node: Node, ctx: MarkdownContext) -> str:
    level = min(max(int_of(attr_of(node, "level", 1), 1), 1), 6)
    return f"{'#' * level} {ctx.inline(node)}".rstrip()


def _bullet_list(node: Node, ctx: MarkdownContext) -> str:
    return "\n".join(ctx.indent(_item_body(i, ctx), "  ", "- ") for i in _items(node))


def _ordered_list(node: Node, ctx: MarkdownContext) -> str:
    # At most nine digits, like CommonMark.
    start = min(max(int_of(attr_of(node, "start", 1), 1), 0), 999_999_999)
    lines = []
    for i, item in enumerate(_items(node)):
        marker = f"{start + i}. "
        lines.append(ctx.indent(_item_body(item, ctx), " " * len(marker), marker))
    return "\n".join(lines)


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def task_marker(item: Node) -> str:
    """Character of the box: `x`, `/` (in progress), `-` (cancelled), or an original status."""
    if attr_of(item, "checked", False) is True:
        return "x"
    status = attr_of(item, "status", None)
    if not isinstance(status, str) or status == "" or len(status) > 16:
        return " "
    if status == "doing":
        return "/"
    if status == "cancelled":
        return "-"
    if len(status) == 1 and status not in "xX":
        return status
    return " "


def due_of(item: Node) -> str | None:
    due = attr_of(item, "due", None)
    return due if isinstance(due, str) and _DATE.match(due) else None


def _task_suffix(item: Node) -> str:
    """Person and due date, at the end of the first line (Obsidian Tasks format)."""
    parts = []
    assignee = attr_of(item, "assignee", None)
    if isinstance(assignee, str) and assignee.strip():
        parts.append("@" + re.sub(r"\s+", " ", assignee.strip()))
    due = due_of(item)
    if due:
        parts.append(f"📅 {due}")
    return " ".join(parts)


def _task_item(item: Node, ctx: MarkdownContext) -> str:
    body = _item_body(item, ctx)
    suffix = _task_suffix(item)
    if suffix:
        first, sep, rest = body.partition("\n")
        body = f"{first} {suffix}".lstrip() + sep + rest
    return ctx.indent(body, "  ", f"- [{task_marker(item)}] ")


def _task_list(node: Node, ctx: MarkdownContext) -> str:
    return "\n".join(_task_item(item, ctx) for item in _items(node))


def _blockquote(node: Node, ctx: MarkdownContext) -> str:
    return ctx.indent(ctx.blocks(node.get("content")), "> ")


def _fence(text: str) -> str:
    """The fence of a code block: longer than any run of backticks in it."""
    return "`" * max([3, *(len(run) + 1 for run in re.findall(r"`{3,}", text))])


def _code_block(node: Node, ctx: MarkdownContext) -> str:
    code = ctx.text(node)
    fence = _fence(code)
    language = str(attr_of(node, "language", ""))
    title = attr_of(node, "title", None)
    info = language
    if isinstance(title, str) and title != "":
        quoted = re.sub(r'["\\]', lambda m: "\\" + m.group(0), title).replace("\n", " ")
        info = f'{language or "text"} title="{quoted}"'
    return f"{fence}{info}\n{code}\n{fence}"


def text_attr(node: Node, name: str) -> str | None:
    value = attr_of(node, name, None)
    return value if isinstance(value, str) and value != "" else None


def _callout(node: Node, ctx: MarkdownContext) -> str:
    tone = attr_of(node, "tone", "info")
    alert = CALLOUT_ALERTS.get(tone if isinstance(tone, str) else "info", "NOTE")
    fold_value = attr_of(node, "fold", "")
    fold = {"closed": "-", "open": "+"}.get(fold_value, "") if isinstance(fold_value, str) else ""
    title = text_attr(node, "title")
    head = f"> [!{alert}]{fold}" + (f" {ctx.escape(title.replace(chr(10), ' '))}" if title else "")
    body = ctx.blocks(node.get("content"))
    return head if body == "" else f"{head}\n{ctx.indent(body, '> ')}"


def _callout_text(node: Node, ctx: MarkdownContext) -> str:
    title = text_attr(node, "title")
    body = "\n".join(ctx.text(child) for child in node.get("content") or [])
    return f"{title}\n{body}" if title else body


# Cells a table is written with at most, those added for merged cells and short rows
# included (same limit in TS). A larger one is written without them.
MAX_TABLE_CELLS = 100_000


def span_of(cell: Node, name: str = "colspan") -> int:
    """Columns (or rows) a cell covers."""
    value = attr_of(cell, name, 1)
    if isinstance(value, bool) or not isinstance(value, int | float) or value != int(value):
        return 1
    return min(int(value), 1000) if value > 1 else 1


def _cell(cell: Node, ctx: MarkdownContext) -> str:
    text = ctx.blocks(cell.get("content"), "\n").replace("|", "\\|")
    return text.replace("\\\n", "<br>").replace("\n", "<br>")


def _row_cells(row: Node, ctx: MarkdownContext, width: int, fill: bool) -> list[str]:
    cells: list[str] = []
    for cell in row.get("content") or []:
        cells.append(_cell(cell, ctx))
        if not fill:
            continue
        cells.extend("" for _ in range(1, span_of(cell)))
    if fill:
        cells.extend("" for _ in range(len(cells), width))
    return cells


def _line(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _table(node: Node, ctx: MarkdownContext) -> str:
    """Table in GitHub's format; without a header row, an empty row takes its place."""
    rows = [row for row in node.get("content") or [] if row.get("type") == "tableRow"]
    if not rows:
        return ""
    width = max(1, *(sum(span_of(c) for c in row.get("content") or []) for row in rows))
    fill = width * len(rows) <= MAX_TABLE_CELLS
    if not fill:
        width = max(1, *(len(row.get("content") or []) for row in rows))
    first = rows[0].get("content") or []
    has_header = bool(first) and all(c.get("type") == "tableHeader" for c in first)
    body = rows[1:] if has_header else rows
    head = _row_cells(rows[0], ctx, width, fill) if has_header else []
    head += [""] * (width - len(head))
    lines = [_line(head), _line(["---"] * width)]
    lines.extend(_line(_row_cells(row, ctx, width, fill)) for row in body)
    return "\n".join(lines)


def _child(node: Node, type_: str) -> Node | None:
    return next((c for c in node.get("content") or [] if c.get("type") == type_), None)


# A `<` of the text in a `<summary>`, raw HTML where Markdown escapes do nothing: written
# `&lt;`, but for the tags of marks (#525). Same rule in TS (`summaryHtml`).
_SUMMARY_LT = re.compile(r"\\<|<(?!/?(?:u|mark|sup|sub)>)")


def summary_html(text: str) -> str:
    """The text of a `<summary>`: no HTML of its own but the tags of marks."""
    return _SUMMARY_LT.sub("&lt;", text)


def _details(node: Node, ctx: MarkdownContext) -> str:
    summary = _child(node, "detailsSummary")
    content = _child(node, "detailsContent")
    body = ctx.blocks(content.get("content")) if content is not None else ""
    title = summary_html(ctx.inline(summary)) if summary is not None else ""
    head = f"<details>\n<summary>{title}</summary>"
    return f"{head}\n\n</details>" if body == "" else f"{head}\n\n{body}\n\n</details>"


def latex_of(node: Node) -> str:
    value = attr_of(node, "latex", "")
    return value if isinstance(value, str) else ""


def _footnote_text(node: Node, _ctx: MarkdownContext) -> str:
    note = attr_of(node, "note", "")
    return f" {note}" if isinstance(note, str) and note != "" else ""


def _footnote(node: Node, ctx: MarkdownContext) -> str:
    note = attr_of(node, "note", "")
    return ctx.footnote(note if isinstance(note, str) else "")


_HREF_UNSAFE = re.compile(r"[\s()<>]")


def _encode(match: re.Match[str]) -> str:
    char = match.group(0)
    return "%20" if char == " " else f"%{ord(char):02X}"


def _href_part(text: str) -> str:
    return _HREF_UNSAFE.sub(_encode, text)


def page_href(page_id: str, anchor: str | None) -> str:
    """Address of a page in the application, like `pageHref` on the client."""
    return f"/p/{_href_part(page_id)}" + (f"#{_href_part(anchor)}" if anchor else "")


class PageNames(Protocol):
    """What the label of a link to a page needs from the conversion."""

    def page_title(self, page_id: str) -> str | None: ...
    def page_aliases(self, page_id: str) -> list[str] | None: ...


def page_link_label(node: Node, ctx: PageNames) -> str:
    page_id = text_attr(node, "pageId")
    label = text_attr(node, "label")
    alias = text_attr(node, "alias")
    if not label and alias:
        # Chosen by an alias (#4): shown while the page keeps it, like the client's `linkText`.
        aliases = ctx.page_aliases(page_id) if page_id else None
        if aliases is None or alias.lower() in {a.lower() for a in aliases}:
            label = alias
    return (
        label
        or (ctx.page_title(page_id) if page_id else None)
        or text_attr(node, "title")
        or "Page"
    )


def _page_link(node: Node, ctx: MarkdownContext) -> str:
    page_id = text_attr(node, "pageId")
    label = page_link_label(node, ctx)
    if not page_id:
        return ctx.escape(label)
    anchor = text_attr(node, "anchor") or None
    href = ctx.page_link_target(page_id, anchor) or page_href(page_id, anchor)
    return f"[{ctx.escape(label)}]({href})"


def _database_view(node: Node, ctx: MarkdownContext) -> str:
    """A database shown in a page (#17): a link to the database page."""
    database_id = text_attr(node, "databaseId")
    if not database_id:
        return ""
    title = ctx.page_title(database_id) or tr("Database")
    href = ctx.page_link_target(database_id, None) or page_href(database_id, None)
    return f"[{ctx.escape(title)}]({href})"


def list_items(node: Node) -> list[dict[str, Any]]:
    items = (node.get("attrs") or {}).get("items")
    if not isinstance(items, list):
        return []
    return [i for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)]


def _page_list(node: Node, ctx: MarkdownContext) -> str:
    """A list of pages or tasks (#93): the list as it was when the page was read, its items
    linking to their pages."""
    lines = []
    for item in list_items(node):
        page_id = item["id"]
        title = ctx.page_title(page_id) or str(item.get("title") or "") or tr("Untitled")
        href = ctx.page_link_target(page_id, None) or page_href(page_id, None)
        link = f"[{ctx.escape(title)}]({href})"
        text = item.get("text")
        if isinstance(text, str) and text:
            due = item.get("due")
            when = f" 📅 {ctx.escape(due)}" if isinstance(due, str) and _DATE.match(due) else ""
            lines.append(f"- {ctx.escape(text)}{when} — {link}")
        else:
            lines.append(f"- {link}")
    return "\n".join(lines)


def _page_list_text(node: Node, _ctx: MarkdownContext) -> str:
    return "\n".join(str(item.get("text") or item.get("title") or "") for item in list_items(node))


def _page_link_text(node: Node, _ctx: MarkdownContext) -> str:
    return text_attr(node, "label") or text_attr(node, "alias") or text_attr(node, "title") or ""


_RAW_FORMATS = {"markdown", "html"}
_LANGUAGE = re.compile(r"^[A-Za-z0-9+_-]{0,20}$")


def _imported_source(node: Node) -> str:
    value = attr_of(node, "source", "")
    return value if isinstance(value, str) else ""


def _imported(node: Node, _ctx: MarkdownContext) -> str:
    """Imported block (ADR 0010): the source as is, or in a code block."""
    fmt = attr_of(node, "format", "")
    fmt = fmt if isinstance(fmt, str) else ""
    source = _imported_source(node)
    if fmt in _RAW_FORMATS:
        return source
    language = fmt if _LANGUAGE.match(fmt) else ""
    fence = _fence(source)
    return f"{fence}{language}\n{source}\n{fence}"


def _file_link(node: Node, ctx: MarkdownContext, *, image: bool = False) -> str:
    name = attr_of(node, "name", "")
    name = name if isinstance(name, str) else ""
    found = file_id(node.get("attrs"))
    if image:
        alt = attr_of(node, "alt", "")
        label = ctx.escape(alt if isinstance(alt, str) else "")
    else:
        label = ctx.escape(name)
    if found is None:
        link = label
    else:
        link = f"{'!' if image else ''}[{label}]({export_path(found, name)})"
    caption = escape_line_start(ctx.inline(node)) if node.get("content") else ""
    return "\n\n".join(part for part in (link, caption) if part)


def _file_text(node: Node, ctx: MarkdownContext, *, key: str = "name") -> str:
    label = attr_of(node, key, "")
    caption = "".join(ctx.text(child) for child in node.get("content") or [])
    return "\n".join(p for p in (label if isinstance(label, str) else "", caption) if p)


def _media(type_: str, *, image: bool = False) -> BlockConverter:
    key = "alt" if image else "name"
    return BlockConverter(
        type_,
        lambda node, ctx: _file_link(node, ctx, image=image),
        lambda node, ctx: _file_text(node, ctx, key=key),
        texts=("alt",) if image else (),
    )


def _delimiter(type_: str, token: str, *, raw: bool = False) -> MarkConverter:
    return MarkConverter(type_, open=lambda _: token, close=lambda _: token, raw=raw)


def _tag(type_: str, name: str) -> MarkConverter:
    return MarkConverter(type_, open=lambda _: f"<{name}>", close=lambda _: f"</{name}>")


def _link_close(attrs: Attrs) -> str:
    href = attrs.get("href")
    return f"]({'' if href is None else href})"


def _columns(node: Node, ctx: MarkdownContext) -> str:
    """Columns: Markdown has none, their content is written one after the other."""
    return ctx.blocks(node.get("content"))


def anchor_of(text: str) -> str:
    """Anchor of a heading, like `anchorOf` on the client (GitHub's rule)."""
    kept = (
        c
        for c in text.strip().lower()
        if c in " _-" or unicodedata.category(c)[0] in ("L", "N", "M")
    )
    return "".join(kept).replace(" ", "-")


def _plain(node: Node) -> str:
    """Text of the `text` nodes only, like `plain` of `headingsOf` on the client."""
    if isinstance(node.get("text"), str):
        return str(node["text"])
    return "".join(_plain(child) for child in node.get("content") or [])


def headings_of(doc: Node) -> list[tuple[str, int, str]]:
    """Headings of a document: (text, level, anchor), in order, without empty headings."""
    out: list[tuple[str, int, str]] = []

    def walk(nodes: list[Node] | None) -> None:
        for node in nodes or []:
            if node.get("type") == "heading":
                text = _plain(node).strip()
                if text:
                    level = min(max(int_of(attr_of(node, "level", 1), 1), 1), 6)
                    out.append((text, level, anchor_of(text)))
            else:
                walk(node.get("content"))

    walk(doc.get("content"))
    return out


def _toc(_node: Node, ctx: MarkdownContext) -> str:
    return ctx.of_document(_contents)


def _contents(doc: Node) -> str:
    """Table of contents: a list of links to the anchors, indented from the highest heading."""
    entries = headings_of(doc)
    if not entries:
        return ""
    top = min(level for _, level, _ in entries)
    lines = (
        f"{'  ' * (level - top)}- [{escape_markdown(text)}](#{anchor})"
        for text, level, anchor in entries
    )
    return "\n".join(lines)


_DATETIME = re.compile(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})Z")


def neutral_date(value: object) -> str | None:
    """Date stored as neutral text: `2026-09-03`, `2026-09-03 12:00 UTC` (issue #6)."""
    if not isinstance(value, str):
        return None
    if _DATE.fullmatch(value):
        return value if _valid_day(value) else None
    match = _DATETIME.fullmatch(value)
    if match and _valid_day(match[1]):
        hour, minute = (int(x) for x in match[2].split(":"))
        if hour <= 23 and minute <= 59:
            return f"{match[1]} {match[2]} UTC"
    return None


def _valid_day(day: str) -> bool:
    try:
        date.fromisoformat(day)
    except ValueError:
        return False
    return True


def neutral_range(node: Node) -> str:
    start = neutral_date(attr_of(node, "start", None))
    if start is None:
        return "Date"
    end = neutral_date(attr_of(node, "end", None))
    return f"{start} → {end}" if end else start


def tab_title(node: Node, index: int) -> str:
    """Title of a tab panel in Markdown and in search text: its own, or "Tab n" (issue #7),
    in the source language whatever the reader's (#510)."""
    title = attr_of(node, "title", None)
    return title.strip() if isinstance(title, str) and title.strip() else f"Tab {index + 1}"


def _tabs(node: Node, ctx: MarkdownContext) -> str:
    """Each panel becomes a `<details>`, the first one open."""
    parts = []
    for index, tab in enumerate(node.get("content") or []):
        body = ctx.blocks(tab.get("content"))
        head = (
            f"<details{' open' if index == 0 else ''}>\n"
            f"<summary>{summary_html(ctx.escape(tab_title(tab, index)))}</summary>"
        )
        parts.append(f"{head}\n\n</details>" if body == "" else f"{head}\n\n{body}\n\n</details>")
    return "\n\n".join(parts)


def _tabs_text(node: Node, ctx: MarkdownContext) -> str:
    return "\n".join(
        "\n".join([tab_title(tab, index), *(ctx.text(c) for c in tab.get("content") or [])])
        for index, tab in enumerate(node.get("content") or [])
    )


def _date_markdown(node: Node, ctx: MarkdownContext) -> str:
    return ctx.escape(neutral_range(node))


def mention_label(node: Node) -> str:
    return text_attr(node, "label") or tr("Person")


def _mention(node: Node, ctx: MarkdownContext) -> str:
    return "@" + ctx.escape(mention_label(node))


core_module = BlockModule(
    id="core",
    name="Core blocks",
    blocks=(
        BlockConverter("paragraph", _paragraph),
        BlockConverter("heading", _heading),
        BlockConverter("bulletList", _bullet_list),
        BlockConverter("orderedList", _ordered_list),
        BlockConverter("listItem", _item_body),
        BlockConverter("taskList", _task_list),
        BlockConverter("taskItem", _item_body),
        BlockConverter("blockquote", _blockquote),
        BlockConverter("codeBlock", _code_block),
        BlockConverter("horizontalRule", lambda _n, _c: "---", lambda _n, _c: ""),
        BlockConverter("hardBreak", lambda _n, _c: "\\\n", lambda _n, _c: "\n"),
        BlockConverter("callout", _callout, _callout_text, texts=("title",)),
        BlockConverter("table", _table),
        BlockConverter("tableRow"),
        BlockConverter("tableHeader"),
        BlockConverter("tableCell"),
        BlockConverter("details", _details),
        BlockConverter("detailsSummary", lambda node, ctx: ctx.inline(node)),
        BlockConverter("detailsContent", lambda node, ctx: ctx.blocks(node.get("content"))),
        BlockConverter(
            "mathBlock", lambda node, _: f"$$\n{latex_of(node)}\n$$", lambda node, _: latex_of(node)
        ),
        BlockConverter(
            "mathInline", lambda node, _: f"${latex_of(node)}$", lambda node, _: latex_of(node)
        ),
        BlockConverter("footnote", _footnote, _footnote_text, texts=("note",)),
        BlockConverter("pageLink", _page_link, _page_link_text, texts=("label",)),
        BlockConverter("mention", _mention, lambda node, _: "@" + mention_label(node)),
        BlockConverter("date", _date_markdown, lambda node, _: neutral_range(node)),
        BlockConverter("columns", _columns),
        BlockConverter("column", lambda node, ctx: ctx.blocks(node.get("content"))),
        BlockConverter("tabs", _tabs, _tabs_text),
        BlockConverter("tab", lambda node, ctx: ctx.blocks(node.get("content")), texts=("title",)),
        BlockConverter("tableOfContents", _toc, lambda _n, _c: ""),
        BlockConverter("databaseView", _database_view, lambda _n, _c: ""),
        BlockConverter("pageList", _page_list, _page_list_text),
        # A button that runs an automation (#250): its label, as text.
        BlockConverter(
            "automationButton",
            lambda node, ctx: ctx.escape(text_attr(node, "label") or ""),
            lambda node, _: text_attr(node, "label") or "",
            texts=("label",),
        ),
        # Its content once expanded (ADR 0028, `synced.py`); nothing otherwise.
        BlockConverter("syncedBlock", lambda node, ctx: ctx.blocks(node.get("content"))),
        # The template of the row's database, filled with its values, once expanded (#347,
        # `documents/row_template.py`); nothing otherwise.
        BlockConverter("templateContent", lambda node, ctx: ctx.blocks(node.get("content"))),
        BlockConverter("importedBlock", _imported, lambda node, _: _imported_source(node)),
        _media("image", image=True),
        _media("video"),
        _media("audio"),
        _media("pdf"),
        _media("file"),
    ),
    # Same order as on the client: the link outside, the code inside.
    marks=(
        MarkConverter("link", open=lambda _: "[", close=_link_close),
        _delimiter("bold", "**"),
        _delimiter("italic", "*"),
        MarkConverter("underline", open=lambda _: "<u>", close=lambda _: "</u>"),
        _delimiter("strike", "~~"),
        _tag("highlight", "mark"),
        _tag("superscript", "sup"),
        _tag("subscript", "sub"),
        _delimiter("code", "`", raw=True),
    ),
)
