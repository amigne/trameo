"""Template content of database rows (#347): the server side of
`packages/workspace/src/row-template.ts`, checked by the same cases
(`row-template-cases.json`).

A database may name one of its templates (`contentTemplate` on its root entry); a row page
shows it in a "Template content" block, filled with the row's own values. Nothing of it is
stored in the row: before a page is converted (exports, search, assistant, API), its
template content blocks receive the rendered blocks as children, like synced blocks
(`trameo.blocks.synced`).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from pycrdt import Doc, Map

from trameo.blocks.content import Node
from trameo.blocks.synced import MAX_CHARS, MAX_NODES, node_weight
from trameo.documents.properties import MAX_TIME_MS
from trameo.documents.tree import PAGES, read_tree

CONTENT_TEMPLATE: Final = "contentTemplate"
# The template a template inherits from (ADR 0026, `automation_ops.TEMPLATE_PARENT`).
TEMPLATE_PARENT: Final = "templateParent"
# Templates a chain goes through at most (#525, `automation_ops.TEMPLATE_DEPTH`).
TEMPLATE_DEPTH: Final = 64
TEMPLATE_CONTENT: Final = "templateContent"
# Characters the values of a row may add to a template; the variables after that stay as
# written (same limit in TypeScript).
MAX_FILLED: Final = 1_000_000
_LEFT_OUT: Final = frozenset({"syncedBlock", TEMPLATE_CONTENT, "databaseView"})
_VARIABLE: Final = re.compile(r"\{\{\s*(?:prop:([^{}]*)|(name|date|author)\s*)\}\}", re.IGNORECASE)
_PARENT_MACRO: Final = re.compile(r"^\s*\{\{\s*parent\s*\}\}\s*$", re.IGNORECASE)
_TIME: Final = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})")


@dataclass(frozen=True, slots=True)
class RowVariables:
    name: str
    date: str
    author: str
    # Text of each column, by `column_key` of its name.
    values: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RenderedRowTemplate:
    content: list[Node]
    # Variables naming a column that does not exist, as written, without duplicates.
    unknown: list[str]


def column_key(name: str) -> str:
    """Column names are compared trimmed, inner spaces collapsed, in lower case."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", name)).strip().lower()


def _plain_text(node: Node) -> str:
    text = node.get("text")
    if isinstance(text, str):
        return text
    return "".join(_plain_text(child) for child in node.get("content") or [])


def render_row_template(template: Node | None, row: RowVariables) -> RenderedRowTemplate:
    """The template's blocks with the row's values in place of the variables."""
    unknown: dict[str, None] = {}
    filled_in = 0
    system = {"name": row.name, "date": row.date, "author": row.author}

    def replace(match: re.Match[str]) -> str:
        nonlocal filled_in
        if match.group(2) is not None:
            value: str | None = system[match.group(2).lower()]
        else:
            value = row.values.get(column_key(match.group(1) or ""))
        if value is None:
            unknown[match.group(0)] = None
            return match.group(0)
        if filled_in + len(value) > MAX_FILLED:
            return match.group(0)
        filled_in += len(value)
        return value

    def walk(node: Node) -> Node | None:
        if node.get("type") in _LEFT_OUT:
            return None
        text = node.get("text")
        if isinstance(text, str):
            filled = _VARIABLE.sub(replace, text)
            return {**node, "text": filled} if filled else None
        children = node.get("content")
        if children is None:
            return dict(node)
        kept = [done for done in (walk(child) for child in children) if done is not None]
        out = {k: v for k, v in node.items() if k != "content"}
        if kept:
            out["content"] = kept
        return out

    content: list[Node] = []
    for block in (template or {}).get("content") or []:
        if block.get("type") == "paragraph" and _PARENT_MACRO.match(_plain_text(block)):
            continue
        done = walk(block)
        if done is not None:
            content.append(done)
    return RenderedRowTemplate(content, list(unknown))


def day_text(ms: object) -> str:
    """A day in UTC, `YYYY-MM-DD`; "" when unknown."""
    if isinstance(ms, bool) or not isinstance(ms, int | float):
        return ""
    if not 0 < ms <= MAX_TIME_MS:
        return ""
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%d")


def _date_text(value: str) -> str:
    time = _TIME.match(value)
    return f"{time.group(1)} {time.group(2)} UTC" if time else value


def _number_text(value: float) -> str:
    if not math.isfinite(value):
        return ""
    if float(value).is_integer() and abs(value) < 2**53:
        return str(int(value))
    return repr(float(value))


@dataclass(frozen=True, slots=True)
class ValueNames:
    # Account id → name; page id → title (a page left out when unknown).
    person: Callable[[str], str]
    page: Callable[[str], str | None]


def value_text(kind: str, options: Sequence[tuple[str, str]], value: Any, names: ValueNames) -> str:
    """Text of a column's value (`options`: (id, name) of its choices)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "✓" if value else "✗"
    if isinstance(value, int | float):
        return _number_text(value)
    option = dict(options)
    if isinstance(value, str):
        return option.get(value, "") if kind == "select" else value
    if isinstance(value, list):
        texts: list[str] = []
        for item in value:
            text: str | None
            if isinstance(item, dict):
                name = item.get("name")
                text = name if isinstance(name, str) else None
            elif not isinstance(item, str):
                text = None
            elif kind == "multiSelect":
                text = option.get(item)
            elif kind in ("person", "createdBy", "editedBy"):
                text = names.person(item)
            elif kind in ("relation", "reverseRelation"):
                text = names.page(item)
            else:
                text = item
            if text:
                texts.append(text)
        return ", ".join(texts)
    if isinstance(value, dict) and isinstance(value.get("start"), str):
        start = _date_text(value["start"])
        end = value.get("end")
        return f"{start} → {_date_text(end)}" if isinstance(end, str) else start
    return ""


@dataclass(frozen=True, slots=True)
class Column:
    id: str
    name: str
    type: str
    options: tuple[tuple[str, str], ...] = ()


def row_variables(
    title: str,
    created_at: object,
    created_by: str | None,
    columns: Sequence[Column],
    values: Mapping[str, Any],
    names: ValueNames,
) -> RowVariables:
    """The variables of a row, from its values (column id → value, formulas computed)."""
    texts: dict[str, str] = {}
    for column in columns:
        key = column_key(column.name)
        if key not in texts:
            texts[key] = value_text(column.type, column.options, values.get(column.id), names)
    return RowVariables(
        name=title.strip(),
        date=day_text(created_at),
        author=names.person(created_by) if created_by else "",
        values=texts,
    )


@dataclass(frozen=True, slots=True)
class ShownTemplate:
    """A row of a database showing a template (#347): what its rendered content reads in
    the root document, to read the row again when it changes."""

    database_id: UUID
    template_id: UUID
    # Name and creation of the row.
    stamp: tuple[str, object, object]
    # The templates its content comes from: the template and the ones it inherits from,
    # the top one first (#450). A change to any of them, or to the chain, changes the row.
    chain: tuple[UUID, ...] = ()


def _chain(nodes: Mapping[UUID, Any], pages: Map[Any], template_id: UUID) -> tuple[UUID, ...]:
    """The template and its ancestors, the top one first (`automation_ops.template_chain`)."""
    chain: list[UUID] = []
    seen: set[UUID] = set()
    current: UUID | None = template_id
    # Bounded like `template_chain` (#525): this runs for every template shown by a
    # database at each change to the root document.
    while current is not None and current not in seen and len(chain) < TEMPLATE_DEPTH:
        node = nodes.get(current)
        if node is None or not node.template or node.trashed_at_ms is not None:
            break
        chain.append(current)
        seen.add(current)
        entry = pages.get(str(current))
        parent = entry.get(TEMPLATE_PARENT) if isinstance(entry, Map) else None
        try:
            current = UUID(parent) if isinstance(parent, str) else None
        except ValueError:
            current = None
    return tuple(reversed(chain))


def template_rows(root: Doc[Any]) -> dict[UUID, ShownTemplate]:
    """Rows of the databases of a root document that name a template, by id."""
    nodes = read_tree(root)
    by_id = {node.id: node for node in nodes}
    pages = root.get(PAGES, type=Map)
    chains: dict[UUID, tuple[UUID, ...]] = {}
    templates: dict[UUID, UUID] = {}
    for node in nodes:
        if node.kind != "database":
            continue
        entry = pages.get(str(node.id))
        raw = entry.get(CONTENT_TEMPLATE) if isinstance(entry, Map) else None
        if isinstance(raw, str):
            try:
                templates[node.id] = UUID(raw)
            except ValueError:
                continue
    out: dict[UUID, ShownTemplate] = {}
    for node in nodes:
        if node.parent_id not in templates or node.kind != "page" or node.template:
            continue
        entry = pages.get(str(node.id))
        get = entry.get if isinstance(entry, Map) else (lambda _key: None)
        template_id = templates[node.parent_id]
        if template_id not in chains:
            chains[template_id] = _chain(by_id, pages, template_id)
        out[node.id] = ShownTemplate(
            node.parent_id,
            template_id,
            (node.title, get("createdAt"), get("createdBy")),
            chains[template_id],
        )
    return out


# The rendered blocks of the template content blocks of a page (None: not a row of a
# database with a template, or a template that cannot be read).
RenderRow = Callable[[], Awaitable[RenderedRowTemplate | None]]


def has_template_content(node: Node) -> bool:
    stack = [node]
    while stack:
        current = stack.pop()
        if current.get("type") == TEMPLATE_CONTENT:
            return True
        stack.extend(current.get("content") or [])
    return False


async def expand_template_content(node: Node, render: RenderRow) -> Node:
    """A copy of `node` whose template content blocks hold the rendered template as
    children (rendered once); left empty outside a row of a database with a template."""
    if not has_template_content(node):
        return node
    rendered = await render()
    blocks = rendered.content if rendered is not None else []
    # The content shown many times in a page does not grow without limit either.
    nodes, chars = node_weight({"content": blocks})
    shown = min(MAX_NODES // nodes, MAX_CHARS // max(chars, 1)) if blocks else 0
    left = max(shown, 1)

    def walk(current: Node) -> Node:
        nonlocal left
        if current.get("type") == TEMPLATE_CONTENT:
            out = {k: v for k, v in current.items() if k != "content"}
            left -= 1
            if blocks and left >= 0:
                out["content"] = [dict(block) for block in blocks]
            return out
        children = current.get("content")
        if not children:
            return current
        return {**current, "content": [walk(child) for child in children]}

    return walk(node)
