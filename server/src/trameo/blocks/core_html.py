"""The core blocks in HTML (#101, ADR 0064)."""

import html
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Mapping
from typing import Any

from trameo.blocks.content import Node
from trameo.blocks.core import (
    CALLOUT_ALERTS,
    attr_of,
    due_of,
    headings_of,
    int_of,
    latex_of,
    list_items,
    mention_label,
    neutral_date,
    neutral_range,
    page_link_label,
    span_of,
    tab_title,
    task_marker,
    text_attr,
)
from trameo.blocks.files import export_path, file_id
from trameo.blocks.html import HtmlContext, HtmlConverter, attributes, escape, safe_href
from trameo.core.i18n import tr

# Named colors (ADR 0009), given by the style sheet; an unknown one is left out.
COLORS = frozenset({"gray", "brown", "orange", "yellow", "green", "blue", "purple", "pink", "red"})
_ALIGN = frozenset({"center", "right", "justify"})
_BLOCK_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
# A longer formula is shown as its source.
MAX_FORMULA = 5_000
_MATHML = "{http://www.w3.org/1998/Math/MathML}"
# What a formula may hold: neither links, nor styles, nor anything that is not MathML.
_MATH_TAGS = frozenset(
    {
        "math",
        "mrow",
        "mi",
        "mn",
        "mo",
        "ms",
        "mtext",
        "mspace",
        "mfrac",
        "msqrt",
        "mroot",
        "mstyle",
        "merror",
        "mpadded",
        "mphantom",
        "msub",
        "msup",
        "msubsup",
        "munder",
        "mover",
        "munderover",
        "mmultiscripts",
        "mprescripts",
        "none",
        "mtable",
        "mtr",
        "mtd",
        "menclose",
    }
)
_MATH_ATTRIBUTES = frozenset(
    {
        "display",
        "mathvariant",
        "mathcolor",
        "mathbackground",
        "mathsize",
        "stretchy",
        "fence",
        "form",
        "separator",
        "lspace",
        "rspace",
        "minsize",
        "maxsize",
        "movablelimits",
        "accent",
        "accentunder",
        "linethickness",
        "width",
        "height",
        "depth",
        "columnalign",
        "rowspacing",
        "columnspacing",
        "columnlines",
        "rowlines",
        "notation",
        "displaystyle",
        "scriptlevel",
        "symmetric",
        "largeop",
        "voffset",
    }
)


def _color(value: object) -> str | None:
    return value if isinstance(value, str) and value in COLORS else None


def _placed(node: Node, ctx: HtmlContext) -> str:
    """What links to a block and its alignment add to its tag."""
    block = attr_of(node, "blockId", None)
    align = attr_of(node, "textAlign", None)
    place = ctx.anchor(block) if isinstance(block, str) and _BLOCK_ID.fullmatch(block) else ""
    return place + (attributes(style=f"text-align:{align}") if align in _ALIGN else "")


def _paragraph(node: Node, ctx: HtmlContext) -> str:
    return f"<p{_placed(node, ctx)}>{ctx.inline(node) or '<br>'}</p>"


def _heading(node: Node, ctx: HtmlContext) -> str:
    # The title of the page is its only first-level heading.
    level = min(max(int_of(attr_of(node, "level", 1), 1), 1), 6) + 1
    tag = f"h{level}" if level <= 6 else "h6"
    found = headings_of({"type": "doc", "content": [node]})
    # Two places may lead here: the identifier of the block and the text of the heading.
    before = f"<span{ctx.anchor(found[0][2])}></span>" if found else ""
    before = "" if before == "<span></span>" else before
    return f"<{tag}{_placed(node, ctx)}>{before}{ctx.inline(node)}</{tag}>"


def _simple(tag: str) -> HtmlConverter:
    def write(node: Node, ctx: HtmlContext) -> str:
        return f"<{tag}{_placed(node, ctx)}>\n{ctx.blocks(node.get('content'))}\n</{tag}>"

    return write


def _item(node: Node, ctx: HtmlContext) -> str:
    return f"<li>{ctx.blocks(node.get('content'))}</li>"


def _ordered_list(node: Node, ctx: HtmlContext) -> str:
    start = min(max(int_of(attr_of(node, "start", 1), 1), 0), 999_999_999)
    first = attributes(start=start if start != 1 else None)
    return f"<ol{first}>\n{ctx.blocks(node.get('content'))}\n</ol>"


def _task(node: Node, ctx: HtmlContext) -> str:
    marker = task_marker(node)
    state = {"x": "done", "/": "doing", "-": "cancelled"}.get(marker)
    details = []
    assignee = attr_of(node, "assignee", None)
    if isinstance(assignee, str) and assignee.strip():
        details.append(f'<span class="mention">@{escape(assignee.strip())}</span>')
    due = due_of(node)
    if due:
        details.append(f'<time datetime="{due}">{due}</time>')
    box = f'<input type="checkbox" disabled{attributes(checked=marker == "x")}>'
    extra = f'<span class="task-details">{" ".join(details)}</span>' if details else ""
    body = ctx.blocks(node.get("content"))
    return f"<li{attributes(class_=state)}>{box}<div>{body}{extra}</div></li>"


def _code(node: Node, ctx: HtmlContext) -> str:
    title = text_attr(node, "title")
    language = attr_of(node, "language", "")
    head = f"<figcaption>{escape(title)}</figcaption>" if title else ""
    named = attributes(data_language=language if isinstance(language, str) and language else None)
    code = f"<pre{named}><code>{escape(ctx.text(node))}</code></pre>"
    return f'<figure class="code">{head}{code}</figure>' if head else code


def _tone(tone: str) -> str:
    return {
        "info": tr("Info"),
        "tip": tr("Tip"),
        "important": tr("Important"),
        "warning": tr("Warning"),
        "danger": tr("Danger"),
        "success": tr("Success"),
        "question": tr("Question"),
        "bug": tr("Bug"),
        "example": tr("Example"),
        "quote": tr("Quote"),
    }[tone]


def _callout(node: Node, ctx: HtmlContext) -> str:
    tone = attr_of(node, "tone", "info")
    tone = tone if isinstance(tone, str) and tone in CALLOUT_ALERTS else "info"
    title = text_attr(node, "title")
    icon = text_attr(node, "icon")
    head = " ".join(escape(part) for part in (icon, title) if part)
    body = ctx.blocks(node.get("content"))
    fold = attr_of(node, "fold", None)
    if fold in ("open", "closed"):
        name = head or escape(_tone(tone))
        opened = attributes(open=fold == "open")
        return (
            f'<details class="callout {tone}"{opened}><summary>{name}</summary>\n{body}\n</details>'
        )
    first = f'<p class="callout-title">{head}</p>\n' if head else ""
    return f'<div class="callout {tone}">\n{first}{body}\n</div>'


def _table(node: Node, ctx: HtmlContext) -> str:
    rows = "\n".join(
        f"<tr>{''.join(_cell(cell, ctx) for cell in row.get('content') or [])}</tr>"
        for row in node.get("content") or []
        if row.get("type") == "tableRow"
    )
    return f'<div class="table"><table>\n{rows}\n</table></div>' if rows else ""


def _cell(cell: Node, ctx: HtmlContext) -> str:
    tag = "th" if cell.get("type") == "tableHeader" else "td"
    columns, rows = span_of(cell, "colspan"), span_of(cell, "rowspan")
    color = _color(attr_of(cell, "background", None))
    given = attributes(
        colspan=columns if columns > 1 else None,
        rowspan=rows if rows > 1 else None,
        class_=f"bg-{color}" if color else None,
    )
    return f"<{tag}{given}>{ctx.blocks(cell.get('content'))}</{tag}>"


def _details(node: Node, ctx: HtmlContext) -> str:
    parts = {child.get("type"): child for child in node.get("content") or []}
    summary, content = parts.get("detailsSummary"), parts.get("detailsContent")
    head = ctx.inline(summary) if summary else ""
    body = ctx.blocks(content.get("content")) if content else ""
    return f"<details>\n<summary>{head or '…'}</summary>\n{body}\n</details>"


def math_html(latex: str, *, block: bool) -> str:
    """A formula as MathML, which browsers draw by themselves; its source if it cannot be
    read."""
    if not latex.strip():
        return ""
    source = f"<code>{escape(latex)}</code>"
    if len(latex) > MAX_FORMULA:
        return source
    try:
        from latex2mathml.converter import convert_to_element

        element = convert_to_element(latex, display="block" if block else "inline")
        _clean_math(element)
        return ElementTree.tostring(element, encoding="unicode", method="html")
    except Exception:  # RecursionError included: a formula nested too deep
        return source


def _clean_math(root: ElementTree.Element) -> None:
    """Keeps MathML only, and gives its characters: the library writes them as entities."""
    for element in root.iter():
        name = element.tag.removeprefix(_MATHML)
        if name not in _MATH_TAGS:
            raise ValueError(name)
        element.tag = name
        for key in list(element.attrib):
            if key not in _MATH_ATTRIBUTES:
                del element.attrib[key]
        if element.text:
            element.text = html.unescape(element.text)


def _math_block(node: Node, _ctx: HtmlContext) -> str:
    return f'<div class="math">{math_html(latex_of(node), block=True)}</div>'


def _math_inline(node: Node, _ctx: HtmlContext) -> str:
    return math_html(latex_of(node), block=False)


def _footnote(node: Node, ctx: HtmlContext) -> str:
    note = attr_of(node, "note", "")
    return ctx.footnote(note if isinstance(note, str) else "")


def _link(href: str | None, label: str) -> str:
    return f"<a{attributes(href=href)}>{escape(label)}</a>" if href else escape(label)


def _page_link(node: Node, ctx: HtmlContext) -> str:
    page_id = text_attr(node, "pageId")
    label = page_link_label(node, ctx)
    return _link(ctx.page_href(page_id, text_attr(node, "anchor")) if page_id else None, label)


def _database(node: Node, ctx: HtmlContext) -> str:
    database = text_attr(node, "databaseId")
    if not database:
        return ""
    title = ctx.page_title(database) or tr("Database")
    return f'<p class="database">{_link(ctx.page_href(database, None), title)}</p>'


def _page_list(node: Node, ctx: HtmlContext) -> str:
    lines = []
    for item in list_items(node):
        page_id = item["id"]
        title = ctx.page_title(page_id) or str(item.get("title") or "") or tr("Untitled")
        link = _link(ctx.page_href(page_id, None), title)
        text = item.get("text")
        if isinstance(text, str) and text:
            due = neutral_date(item.get("due"))
            when = f" <time>{due}</time>" if due else ""
            link = f"{escape(text)}{when} — {link}"
        lines.append(f"<li>{link}</li>")
    return "<ul>\n" + "\n".join(lines) + "\n</ul>" if lines else ""


def _mention(node: Node, _ctx: HtmlContext) -> str:
    return f'<span class="mention">@{escape(mention_label(node))}</span>'


def _date(node: Node, _ctx: HtmlContext) -> str:
    return f"<time>{escape(neutral_range(node))}</time>"


def _columns(node: Node, ctx: HtmlContext) -> str:
    return f'<div class="columns">\n{ctx.blocks(node.get("content"))}\n</div>'


def _column(node: Node, ctx: HtmlContext) -> str:
    width = attr_of(node, "width", 1)
    grow = width if isinstance(width, int | float) and 0 < width <= 100 else 1
    return f'<div style="flex-grow:{grow:g}">\n{ctx.blocks(node.get("content"))}\n</div>'


def _tabs(node: Node, ctx: HtmlContext) -> str:
    """The panes one after the other, each under its title: nothing hides, nothing needs a
    script."""
    parts = []
    for index, tab in enumerate(node.get("content") or []):
        icon = text_attr(tab, "icon")
        title = escape(" ".join(p for p in (icon, tab_title(tab, index)) if p))
        body = ctx.blocks(tab.get("content"))
        parts.append(f"<section>\n<p>{title}</p>\n{body}\n</section>")
    return '<div class="tabs">\n' + "\n".join(parts) + "\n</div>" if parts else ""


def _contents(doc: Node) -> str:
    entries = headings_of(doc)
    if not entries:
        return ""
    top = min(level for _, level, _ in entries)
    lines = "\n".join(
        f'<li style="margin-left:{(level - top) * 1.25:g}em">'
        f"<a{attributes(href='#' + anchor)}>{escape(text)}</a></li>"
        for text, level, anchor in entries
    )
    return f'<nav class="toc"><ul>\n{lines}\n</ul></nav>'


def _toc(_node: Node, ctx: HtmlContext) -> str:
    return ctx.of_document(_contents)


def _button(node: Node, _ctx: HtmlContext) -> str:
    label = text_attr(node, "label")
    return f"<p>{escape(label)}</p>" if label else ""


def _imported(node: Node, _ctx: HtmlContext) -> str:
    """An imported block Trameo could not read: its source, never run."""
    source = text_attr(node, "source")
    return f"<pre>{escape(source)}</pre>" if source else ""


def _content(node: Node, ctx: HtmlContext) -> str:
    return ctx.blocks(node.get("content"))


def _figure(kind: str) -> HtmlConverter:
    def write(node: Node, ctx: HtmlContext) -> str:
        name = text_attr(node, "name") or ""
        found = file_id(node.get("attrs"))
        caption = ctx.inline(node) if node.get("content") else ""
        shown = f"<figcaption>{caption}</figcaption>" if caption else ""
        path = file_href(export_path(found, name)) if found else None
        if kind == "image":
            alt = text_attr(node, "alt") or ""
            width = attr_of(node, "width", None)
            size = width if isinstance(width, int | float) and 0 < width <= 10_000 else None
            media = (
                f"<img{attributes(src=path)}{attributes(alt=alt or name)}"
                f"{attributes(width=int(size) if size else None)}>"
                if path
                else escape(alt)
            )
        elif path is None:
            media = escape(name)
        elif kind in ("video", "audio"):
            media = f"<{kind} controls{attributes(src=path)}>{_link(path, name)}</{kind}>"
        else:
            media = f'<span class="file">📎 {_link(path, name or tr("File"))}</span>'
        align = attr_of(node, "align", None)
        place = attributes(class_=align if align in ("center", "right") else None)
        return f"<figure{place}>{media}{shown}</figure>" if media or shown else ""

    return write


def file_href(path: str) -> str:
    """Link to a file of the archive: its name is not an address."""
    return re.sub(r"[%?#\s]", lambda m: f"%{ord(m.group(0)):02X}", path)


CORE_BLOCKS: Mapping[str, HtmlConverter] = {
    "paragraph": _paragraph,
    "heading": _heading,
    "bulletList": _simple("ul"),
    "orderedList": _ordered_list,
    "listItem": _item,
    "taskList": lambda node, ctx: f'<ul class="tasks">\n{ctx.blocks(node.get("content"))}\n</ul>',
    "taskItem": _task,
    "blockquote": _simple("blockquote"),
    "codeBlock": _code,
    "horizontalRule": lambda _n, _c: "<hr>",
    "hardBreak": lambda _n, _c: "<br>",
    "callout": _callout,
    "table": _table,
    "details": _details,
    "mathBlock": _math_block,
    "mathInline": _math_inline,
    "footnote": _footnote,
    "pageLink": _page_link,
    "mention": _mention,
    "date": _date,
    "columns": _columns,
    "column": _column,
    "tabs": _tabs,
    "tableOfContents": _toc,
    "databaseView": _database,
    "pageList": _page_list,
    "automationButton": _button,
    "syncedBlock": _content,
    "templateContent": _content,
    "importedBlock": _imported,
    "image": _figure("image"),
    "video": _figure("video"),
    "audio": _figure("audio"),
    "pdf": _figure("pdf"),
    "file": _figure("file"),
}


def _tag(name: str) -> Callable[[Mapping[str, Any]], tuple[str, str]]:
    return lambda _: (f"<{name}>", f"</{name}>")


def _link_mark(attrs: Mapping[str, Any]) -> tuple[str, str] | None:
    href = safe_href(attrs.get("href"))
    return None if href is None else (f"<a{attributes(href=href)}>", "</a>")


def _highlight(attrs: Mapping[str, Any]) -> tuple[str, str]:
    color = _color(attrs.get("color"))
    return (f"<mark{attributes(class_=f'bg-{color}' if color else None)}>", "</mark>")


def _text_color(attrs: Mapping[str, Any]) -> tuple[str, str] | None:
    color = _color(attrs.get("color"))
    return None if color is None else (f'<span class="text-{color}">', "</span>")


# The opening and closing tags of a mark; None: the text alone.
CORE_MARKS: Mapping[str, Callable[[Mapping[str, Any]], tuple[str, str] | None]] = {
    "link": _link_mark,
    "bold": _tag("strong"),
    "italic": _tag("em"),
    "underline": _tag("u"),
    "strike": _tag("s"),
    "highlight": _highlight,
    "textColor": _text_color,
    "superscript": _tag("sup"),
    "subscript": _tag("sub"),
    "code": _tag("code"),
}

__all__ = ["COLORS", "CORE_BLOCKS", "CORE_MARKS", "file_href", "math_html"]
