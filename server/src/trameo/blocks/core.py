"""Blocs de base : miroir de `packages/blocks-core`."""

from typing import Any

from trameo.blocks.content import Node
from trameo.blocks.files import export_path, file_id
from trameo.blocks.markdown import escape_line_start
from trameo.blocks.registry import (
    Attrs,
    BlockConverter,
    BlockModule,
    MarkConverter,
    MarkdownContext,
)

CALLOUT_ALERTS = {"info": "NOTE", "tip": "TIP", "warning": "WARNING", "danger": "CAUTION"}


def _attr(node: Node, name: str, fallback: Any) -> Any:
    value = (node.get("attrs") or {}).get(name)
    return fallback if value is None else value


def _int(value: Any, fallback: int) -> int:
    """Entier tronqué, ou `fallback` si la valeur n'est pas un nombre (comme `intAttr`)."""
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
    level = min(max(_int(_attr(node, "level", 1), 1), 1), 6)
    return f"{'#' * level} {ctx.inline(node)}".rstrip()


def _bullet_list(node: Node, ctx: MarkdownContext) -> str:
    return "\n".join(ctx.indent(_item_body(i, ctx), "  ", "- ") for i in _items(node))


def _ordered_list(node: Node, ctx: MarkdownContext) -> str:
    start = _int(_attr(node, "start", 1), 1)
    lines = []
    for i, item in enumerate(_items(node)):
        marker = f"{start + i}. "
        lines.append(ctx.indent(_item_body(item, ctx), " " * len(marker), marker))
    return "\n".join(lines)


def _task_list(node: Node, ctx: MarkdownContext) -> str:
    lines = []
    for item in _items(node):
        box = "[x]" if _attr(item, "checked", False) is True else "[ ]"
        lines.append(ctx.indent(_item_body(item, ctx), "  ", f"- {box} "))
    return "\n".join(lines)


def _blockquote(node: Node, ctx: MarkdownContext) -> str:
    return ctx.indent(ctx.blocks(node.get("content")), "> ")


def _code_block(node: Node, ctx: MarkdownContext) -> str:
    code = ctx.text(node)
    fence = "```"
    while fence in code:
        fence += "`"
    language = _attr(node, "language", "")
    return f"{fence}{language}\n{code}\n{fence}"


def _callout(node: Node, ctx: MarkdownContext) -> str:
    tone = _attr(node, "tone", "info")
    alert = CALLOUT_ALERTS.get(tone if isinstance(tone, str) else "info", "NOTE")
    body = ctx.blocks(node.get("content"))
    return f"> [!{alert}]" if body == "" else f"> [!{alert}]\n{ctx.indent(body, '> ')}"


def _file_link(node: Node, ctx: MarkdownContext, *, image: bool = False) -> str:
    name = _attr(node, "name", "")
    name = name if isinstance(name, str) else ""
    found = file_id(node.get("attrs"))
    if image:
        alt = _attr(node, "alt", "")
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
    label = _attr(node, key, "")
    caption = "".join(ctx.text(child) for child in node.get("content") or [])
    return "\n".join(p for p in (label if isinstance(label, str) else "", caption) if p)


def _media(type_: str, *, image: bool = False) -> BlockConverter:
    key = "alt" if image else "name"
    return BlockConverter(
        type_,
        lambda node, ctx: _file_link(node, ctx, image=image),
        lambda node, ctx: _file_text(node, ctx, key=key),
    )


def _delimiter(type_: str, token: str, *, raw: bool = False) -> MarkConverter:
    return MarkConverter(type_, open=lambda _: token, close=lambda _: token, raw=raw)


def _link_close(attrs: Attrs) -> str:
    href = attrs.get("href")
    return f"]({'' if href is None else href})"


core_module = BlockModule(
    id="core",
    name="Blocs de base",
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
        BlockConverter("callout", _callout),
        _media("image", image=True),
        _media("video"),
        _media("audio"),
        _media("pdf"),
        _media("file"),
    ),
    # Même ordre que côté client : le lien à l'extérieur, le code à l'intérieur.
    marks=(
        MarkConverter("link", open=lambda _: "[", close=_link_close),
        _delimiter("bold", "**"),
        _delimiter("italic", "*"),
        MarkConverter("underline", open=lambda _: "<u>", close=lambda _: "</u>"),
        _delimiter("strike", "~~"),
        _delimiter("code", "`", raw=True),
    ),
)
