"""Lists of pages computed when a page is shown (#93): the child pages of a page, the pages
with a tag or a property value, the pages changed last, the open tasks of the workspace.

The client computes them live from the tree it holds (`packages/workspace/src/page-lists.ts`)
and asks the server for the tasks; exports, PDF and the assistant get the list as it is at
that moment, written into the block (`items`) by `expand_page_lists`.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map, XmlFragment

from trameo.blocks import Node
from trameo.blocks.content import fragment_to_json
from trameo.documents.properties import ValueReader, database_columns, page_values
from trameo.documents.tree import CONTENT, ai_levels, effective_parents, in_trash, read_tree

PAGE_LIST = "pageList"
LIST_KINDS = ("children", "tagged", "recent", "tasks")
TAGS_PROPERTY = "tags"
DEFAULT_LIMIT = 10
MAX_LIMIT = 100
# Pages read to find open tasks, the last changed first.
MAX_TASK_PAGES = 300
# List blocks of a page whose items are computed when it is read; the rest are left empty,
# so a page packed with lists cannot make one read load the workspace many times over (#677).
MAX_LISTS = 50

LoadDoc = Callable[[str], Awaitable[Doc[Any]]]


@dataclass(frozen=True, slots=True)
class ListedPage:
    id: UUID
    title: str
    icon: str | None


@dataclass(frozen=True, slots=True)
class OpenTask:
    page_id: UUID
    page_title: str
    text: str
    due: str | None
    assignee: str | None


def clamp_limit(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return DEFAULT_LIMIT
    return max(1, min(MAX_LIMIT, int(value)))


def _edited_at(pages: Map[Any], page_id: UUID) -> float:
    entry = pages.get(str(page_id))
    value = entry.get("editedAt") if isinstance(entry, Map) else None
    if not isinstance(value, int | float):
        value = entry.get("createdAt") if isinstance(entry, Map) else None
    return float(value) if isinstance(value, int | float) else 0.0


def _matches(
    root: Doc[Any],
    page_id: UUID,
    tags: tuple[UUID, ...],
    prop: str,
    value: str,
    reader: ValueReader,
) -> bool:
    if prop == TAGS_PROPERTY:
        return any(str(tag) == value for tag in tags)
    for definition, found in page_values(root, page_id, reader=reader):
        if definition.id != prop:
            continue
        if isinstance(found, bool):
            return value == ("true" if found else "false")
        if isinstance(found, list):
            return value in [str(v) for v in found]
        return str(found) == value
    # An unchecked box has no value.
    return value == "false" and _is_checkbox(reader, prop)


def _is_checkbox(reader: ValueReader, prop: str) -> bool:
    return any(p.id == prop and p.type == "checkbox" for p in reader.props)


def listed_pages(
    root: Doc[Any],
    kind: str,
    here: UUID,
    *,
    source: UUID | None = None,
    prop: str | None = None,
    value: str | None = None,
    limit: int = DEFAULT_LIMIT,
    levels: tuple[str, ...] | None = None,
) -> list[ListedPage]:
    """Pages of a list (not the tasks), from the workspace's root document: those in the
    trash, templates and folders left out. `children`: under `source` (default `here`), in
    tree order; `tagged`: with the tag or property value, in tree order (at most
    `MAX_LIMIT` each); `recent`: the `limit` changed last, `here` left out. With `levels`,
    only the pages whose AI access is one of them (#670)."""
    nodes = read_tree(root)
    parents = effective_parents(nodes)
    trashed = in_trash(nodes, parents)
    readable = _readable(nodes, parents, levels)
    shown = [
        n
        for n in nodes
        if n.kind in ("page", "database")
        and not n.template
        and n.id not in trashed
        and readable(n.id)
    ]
    if kind == "children":
        parent = source or here
        found = sorted(
            (n for n in shown if parents.get(n.id) == parent), key=lambda n: (n.order, str(n.id))
        )
        return [ListedPage(n.id, n.title, n.icon) for n in found[:MAX_LIMIT]]
    if kind == "tagged":
        if not prop or not value:
            return []
        kept = {n.id for n in shown}
        columns = database_columns(root)
        if not any(p.id == prop and p.type == "formula" for p in columns):
            columns = [p for p in columns if p.id == prop]
        reader = ValueReader(columns)
        found = [
            n
            for n in _tree_order(nodes, parents)
            if n.id in kept and _matches(root, n.id, n.tag_ids, prop, value, reader)
        ]
        return [ListedPage(n.id, n.title, n.icon) for n in found[:MAX_LIMIT]]
    if kind == "recent":
        pages = root.get("pages", type=Map)
        found = sorted((n for n in shown if n.id != here), key=lambda n: -_edited_at(pages, n.id))
        return [ListedPage(n.id, n.title, n.icon) for n in found[:limit]]
    return []


def _readable(
    nodes: list[Any], parents: dict[UUID, UUID | None], levels: tuple[str, ...] | None
) -> Callable[[UUID], bool]:
    """Whether a page may be shown to a model reading with `levels` (#112, #670); every page
    when `levels` is None."""
    if levels is None:
        return lambda _page: True
    found = ai_levels(nodes, parents)
    return lambda page: found.get(page, "off") in levels


def _tree_order(nodes: list[Any], parents: dict[UUID, UUID | None]) -> list[Any]:
    """Depth first, siblings by their order key, as the sidebar shows them."""
    children: dict[UUID | None, list[Any]] = {}
    for node in nodes:
        children.setdefault(parents.get(node.id), []).append(node)
    for siblings in children.values():
        siblings.sort(key=lambda n: (n.order, str(n.id)))
    out: list[Any] = []

    waiting = list(reversed(children.get(None, [])))
    while waiting:
        node = waiting.pop()
        out.append(node)
        waiting += reversed(children.get(node.id, []))
    return out


def _text(node: Node) -> str:
    if node.get("type") == "text":
        return str(node.get("text", ""))
    if node.get("type") == "pageLink":
        attrs = node.get("attrs") or {}
        return str(attrs.get("label") or attrs.get("title") or "")
    return "".join(_text(child) for child in node.get("content") or [])


def open_tasks_of(content: Node) -> list[tuple[str, str | None, str | None]]:
    """Open tasks of a page's content (neither checked nor cancelled), in reading order:
    the text of their first line, their due date and person."""
    out: list[tuple[str, str | None, str | None]] = []

    def walk(node: Node) -> None:
        if node.get("type") == "taskItem":
            attrs = node.get("attrs") or {}
            if attrs.get("checked") is not True and attrs.get("status") != "cancelled":
                first = next(iter(node.get("content") or []), None)
                text = " ".join(_text(first).split()) if first else ""
                if text:
                    due = attrs.get("due")
                    who = attrs.get("assignee")
                    out.append(
                        (
                            text,
                            due if isinstance(due, str) and due else None,
                            who.strip() if isinstance(who, str) and who.strip() else None,
                        )
                    )
        for child in node.get("content") or []:
            walk(child)

    walk(content)
    return out


async def open_tasks(
    root: Doc[Any],
    load_doc: LoadDoc,
    *,
    scope: UUID | None = None,
    limit: int = DEFAULT_LIMIT,
    levels: tuple[str, ...] | None = None,
) -> list[OpenTask]:
    """Open tasks of the pages of the workspace (under `scope` when given), the pages
    changed last first; `load_doc` must only load the workspace's own documents. With
    `levels`, only the pages whose AI access is one of them (#670)."""
    nodes = read_tree(root)
    parents = effective_parents(nodes)
    trashed = in_trash(nodes, parents)
    readable = _readable(nodes, parents, levels)

    def under(page: UUID) -> bool:
        current: UUID | None = page
        while current is not None:
            if current == scope:
                return True
            current = parents.get(current)
        return False

    pages = root.get("pages", type=Map)
    candidates = sorted(
        (
            n
            for n in nodes
            if n.kind == "page"
            and not n.template
            and n.id not in trashed
            and readable(n.id)
            and (scope is None or under(n.id))
        ),
        key=lambda n: -_edited_at(pages, n.id),
    )[:MAX_TASK_PAGES]
    found: list[OpenTask] = []
    for node in candidates:
        doc = await load_doc(str(node.id))
        content = fragment_to_json(doc.get(CONTENT, type=XmlFragment))
        for text, due, who in open_tasks_of(content):
            found.append(OpenTask(node.id, node.title, text, due, who))
            if len(found) >= limit:
                return found
    return found


def _list_attrs(node: Node) -> dict[str, Any]:
    attrs = node.get("attrs")
    return attrs if isinstance(attrs, dict) else {}


def _uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except ValueError:
        return None


async def expand_page_lists(
    content: Node,
    page_id: UUID,
    root: Doc[Any],
    load_doc: LoadDoc,
    levels: tuple[str, ...] | None = None,
) -> Node:
    """Writes into each list block of a page its items as they are now (`items`), for the
    reads that do not compute it: exports, PDF, search, assistant. With `levels` (a model
    reads it), only the pages whose AI access is one of them (#670). At most `MAX_LISTS`
    blocks are computed, and each workspace document is loaded once (#677)."""
    if not has_page_list(content):
        return content

    # A read of one page loads each of the workspace's documents at most once, so several
    # task lists do not scan the workspace again and again (#677).
    cache: dict[str, Doc[Any]] = {}

    async def load_once(doc_id: str) -> Doc[Any]:
        doc = cache.get(doc_id)
        if doc is None:
            doc = await load_doc(doc_id)
            cache[doc_id] = doc
        return doc

    remaining = MAX_LISTS

    async def walk(node: Node) -> Node:
        nonlocal remaining
        if node.get("type") == PAGE_LIST:
            attrs = dict(_list_attrs(node))
            if remaining > 0:
                attrs["items"] = await _items(attrs, page_id, root, load_once, levels)
            else:
                attrs["items"] = []
            remaining -= 1
            return {**node, "attrs": attrs}
        children = node.get("content")
        if not children:
            return node
        return {**node, "content": [await walk(child) for child in children]}

    return await walk(content)


def has_page_list(node: Node) -> bool:
    """Whether a content holds a list block."""
    if node.get("type") == PAGE_LIST:
        return True
    return any(has_page_list(child) for child in node.get("content") or [])


async def _items(
    attrs: dict[str, Any],
    page_id: UUID,
    root: Doc[Any],
    load_doc: LoadDoc,
    levels: tuple[str, ...] | None,
) -> list[dict[str, Any]]:
    kind = attrs.get("list")
    limit = clamp_limit(attrs.get("limit"))
    source = _uuid(attrs.get("pageId"))
    if kind == "tasks":
        tasks = await open_tasks(root, load_doc, scope=source, limit=limit, levels=levels)
        return [
            {"id": str(t.page_id), "title": t.page_title, "text": t.text, "due": t.due}
            for t in tasks
        ]
    if kind not in LIST_KINDS:
        return []
    prop = attrs.get("property")
    value = attrs.get("value")
    pages = listed_pages(
        root,
        str(kind),
        page_id,
        source=source,
        prop=prop if isinstance(prop, str) else None,
        value=value if isinstance(value, str) else None,
        limit=limit,
        levels=levels,
    )
    return [{"id": str(p.id), "title": p.title} for p in pages]
