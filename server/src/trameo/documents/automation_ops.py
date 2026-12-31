"""Page operations of automation actions on the server (#249, ADR 0044).

Each function changes a Yjs document the way a person's edit would on a device
(`packages/workspace`) and returns the update to apply through the sync hub, or None
when nothing changed. Template content follows ADR 0026: `{{PARENT}}` expanded, the
variables `{{date}}`, `{{time}}`, `{{title}}` and `{{author}}` replaced.
"""

from __future__ import annotations

import copy
import json
import re
import time
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map, Text, XmlElement, XmlFragment, XmlText

from trameo.blocks.content import fragment_to_json, insert_nodes, write_fragment
from trameo.core.page_width import DEFAULT_PAGE_WIDTH, PageWidth
from trameo.documents.properties import (
    PROP_PREFIX,
    PROPERTY_ORDER,
    PropertyWriter,
    read_properties,
    root_entry,
)
from trameo.documents.rows import find_column, stored_value
from trameo.documents.tree import (
    CONTENT,
    META,
    PAGES,
    READ_AT,
    SAVED_AT,
    SAVED_URL,
    SCHEMA_VERSION,
    SCRATCHPAD,
    SYNCED_KIND,
    TAG_COLORS,
    TAG_PREFIX,
    TAGS,
    clean_tag_name,
    effective_parents,
    order_after,
    read_tags,
    read_tree,
    tag_key,
)

Node = dict[str, Any]
TEMPLATE_PARENT = "templateParent"
PARENT_MACRO = re.compile(r"^\s*\{\{\s*parent\s*\}\}\s*$", re.IGNORECASE)
VARIABLE = re.compile(r"\{\{\s*(date|time|title|author)\s*\}\}", re.IGNORECASE)
# The order of the properties in the page (#396) goes with them.
TEMPLATE_KEYS = ("icon", "cover", "width", "description", PROPERTY_ORDER)


class OperationError(ValueError):
    """The operation cannot be done (a page or a heading that does not exist…)."""


def _changes(doc: Doc[Any], change: Callable[[], Any]) -> tuple[Any, bytes | None]:
    before = doc.get_state()
    baseline = doc.get_update(before)
    with doc.transaction(origin="automation"):
        result = change()
    update = doc.get_update(before)
    return result, (update if update != baseline else None)


def _entry(root: Doc[Any], page_id: UUID) -> Map[Any]:
    entry = root_entry(root, page_id)
    if entry is None:
        raise OperationError("The page does not exist.")
    return entry


def _stamp(entry: Map[Any], user: UUID) -> None:
    entry["editedAt"] = float(time.time() * 1000)
    entry["editedBy"] = str(user)


# --- Templates ---------------------------------------------------------------------------


# Templates a chain goes through at most, the template included (#525): beyond, its
# farthest ancestors are left out. Same bound in TS (`MAX_TEMPLATE_DEPTH`).
TEMPLATE_DEPTH = 64


def template_chain(root: Doc[Any], template_id: UUID) -> list[UUID]:
    """The template and its ancestors, from the top one down to it (`templates.ts`)."""
    nodes = {n.id: n for n in read_tree(root)}
    chain: list[UUID] = []
    seen: set[UUID] = set()
    current: UUID | None = template_id
    while current is not None and current not in seen and len(chain) < TEMPLATE_DEPTH:
        node = nodes.get(current)
        if node is None or not node.template or node.trashed_at_ms is not None:
            break
        chain.insert(0, current)
        seen.add(current)
        entry = root_entry(root, current)
        parent = entry.get(TEMPLATE_PARENT) if entry is not None else None
        try:
            current = UUID(parent) if isinstance(parent, str) else None
        except ValueError:
            current = None
    return chain


def fill_text(text: str, variables: Mapping[str, str]) -> str:
    return VARIABLE.sub(lambda m: variables.get(m.group(1).lower(), ""), text)


def _plain(node: Node) -> str:
    if node.get("type") == "text":
        return str(node.get("text", ""))
    return "".join(_plain(child) for child in node.get("content", []))


# Characters the variables may add to a template: those after that stay as written. Same
# bound in TS (`template-content.ts`).
MAX_FILLED = 1_000_000


def _fill_all(blocks: Sequence[Node], variables: Mapping[str, str]) -> list[Node]:
    filled_in = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal filled_in
        value = variables.get(match.group(1).lower(), "")
        if filled_in + len(value) > MAX_FILLED:
            return match.group(0)
        filled_in += len(value)
        return value

    def fill(node: Node) -> Node:
        if node.get("type") == "text":
            return {**node, "text": VARIABLE.sub(replace, str(node.get("text", "")))}
        if "content" in node:
            return {**node, "content": [fill(c) for c in node["content"]]}
        return node

    return [fill(block) for block in blocks]


# Blocks an expansion may go through, `{{PARENT}}` lines included (#456): beyond them,
# the rest is dropped. A chain of templates each repeating `{{PARENT}}` grows as m^k.
# Same bound in TS (`template-content.ts`).
MAX_TEMPLATE_BLOCKS = 5000
# Size of the blocks an expansion copies, in characters of their serialized form (#522):
# one large block repeated through the chain counts for its size, not as one block.
MAX_TEMPLATE_SIZE = 2_000_000


def _size(block: Node) -> int:
    return len(json.dumps(block, ensure_ascii=False, separators=(",", ":")))


def expand_template(
    template_id: UUID,
    content_of: Callable[[UUID], Node | None],
    parent_of: Callable[[UUID], UUID | None],
) -> list[Node]:
    """Copies of the blocks of a template, `{{PARENT}}` replaced by the parent's blocks,
    recursively (a cycle or a missing parent drops it); variables left as they are. At
    most `MAX_TEMPLATE_BLOCKS` blocks are gone through, and `MAX_TEMPLATE_SIZE` copied:
    the rest is dropped."""
    budget = MAX_TEMPLATE_BLOCKS
    room = MAX_TEMPLATE_SIZE

    def walk(page: UUID, seen: frozenset[UUID]) -> list[Node]:
        nonlocal budget, room
        doc = content_of(page)
        if doc is None:
            return []
        parent = parent_of(page)
        out: list[Node] = []
        for block in doc.get("content", []):
            if budget <= 0:
                break
            budget -= 1
            # Counted before it is read, the line that stands for the parent as well.
            room -= _size(block)
            if room < 0:
                budget = 0
                break
            if block.get("type") == "paragraph" and PARENT_MACRO.match(_plain(block)):
                if parent is not None and parent not in seen:
                    out.extend(walk(parent, seen | {parent}))
                continue
            out.append(copy.deepcopy(block))
        return out

    return walk(template_id, frozenset({template_id}))


def render_template(
    template_id: UUID,
    content_of: Callable[[UUID], Node | None],
    parent_of: Callable[[UUID], UUID | None],
    variables: Mapping[str, str],
) -> list[Node]:
    """The blocks of a template: `{{PARENT}}` replaced by the parent's blocks, recursively
    (a cycle or a missing parent drops it), variables filled."""
    return _fill_all(expand_template(template_id, content_of, parent_of), variables)


def content_json(doc: Doc[Any]) -> Node:
    return fragment_to_json(doc.get(CONTENT, type=XmlFragment))


# --- Pages -------------------------------------------------------------------------------


def create_page(
    root: Doc[Any],
    *,
    title: str,
    parent: UUID | None,
    template_id: UUID | None,
    created_by: UUID,
    variables: Mapping[str, str],
    extra: Mapping[str, Any] | None = None,
    width: PageWidth = DEFAULT_PAGE_WIDTH,
) -> tuple[UUID, str, bytes]:
    """A new page under `parent` (None: the root), last; with a template, its attributes
    and those of its ancestors (a child's own win). Returns its id, its title and the
    update of the root document. The content is written apart (`write_content`).
    `extra`: more keys of its entry. `width`: the one of the workspace, or chosen by the
    person (#1039); a width chosen on a template wins."""
    nodes = {n.id: n for n in read_tree(root)}
    if parent is not None and (parent not in nodes or nodes[parent].trashed_at_ms is not None):
        raise OperationError("The folder does not exist.")
    chain = template_chain(root, template_id) if template_id is not None else []
    if template_id is not None and not chain:
        raise OperationError("The template does not exist.")
    if not title and chain:
        template_title = nodes[chain[-1]].title
        if "{{" in template_title:
            title = fill_text(template_title, variables)
    last = max(
        (n.order for n in nodes.values() if n.parent_id == parent and n.trashed_at_ms is None),
        default=None,
    )
    page_id = uuid.uuid4()

    def change() -> None:
        meta = root.get(META, type=Map)
        if (meta.get("schema") or 0) < SCHEMA_VERSION:
            meta["schema"] = SCHEMA_VERSION
        pages = root.get(PAGES, type=Map)
        pages[str(page_id)] = Map(
            {
                "kind": "page",
                "parent": str(parent) if parent is not None else None,
                "order": order_after(last),
                "title": Text(title),
                "icon": None,
                "trashedAt": None,
                "createdAt": float(time.time() * 1000),
                "createdBy": str(created_by),
                **({"width": width} if width != "narrow" else {}),
                **(extra or {}),
            }
        )
        entry = pages[str(page_id)]
        for source in chain:
            template = root_entry(root, source)
            if template is None:
                continue
            for key, value in template.items():
                if key.startswith(PROP_PREFIX):
                    entry[key] = copy.deepcopy(_plain_value(value))
                elif key.startswith(TAG_PREFIX) and value is True:
                    entry[key] = True
            for key in TEMPLATE_KEYS:
                value = template.get(key)
                if value not in (None, ""):
                    entry[key] = copy.deepcopy(_plain_value(value))

    _, update = _changes(root, change)
    if update is None:  # pragma: no cover - a new entry always changes the document
        raise OperationError("The page could not be created.")
    return page_id, title, update


def _plain_value(value: Any) -> Any:
    if isinstance(value, Map):
        return {k: _plain_value(v) for k, v in value.items()}
    if isinstance(value, Text):
        return str(value)
    return value


def write_content(page: Doc[Any], blocks: Sequence[Node]) -> bytes | None:
    """Writes blocks into an empty page document (a new page)."""
    fragment = page.get(CONTENT, type=XmlFragment)
    _, update = _changes(page, lambda: write_fragment(fragment, {"content": list(blocks)}))
    return update


def replace_content(page: Doc[Any], blocks: Sequence[Node]) -> bytes | None:
    """Replaces the content of a page with blocks (an AI agent writing over it, #97)."""
    fragment = page.get(CONTENT, type=XmlFragment)

    def change() -> None:
        del fragment.children[:]
        write_fragment(fragment, {"content": list(blocks)})

    _, update = _changes(page, change)
    return update


# --- Content -----------------------------------------------------------------------------


def _text_of(element: Any) -> str:
    if isinstance(element, XmlText):
        return str(element)
    if isinstance(element, XmlElement | XmlFragment):
        return "".join(_text_of(child) for child in element.children)
    return ""


def _level(element: Any) -> int | None:
    if isinstance(element, XmlElement) and element.tag == "heading":
        try:
            return int(element.attributes.get("level") or 1)
        except TypeError, ValueError:
            return 1
    return None


def section(fragment: XmlFragment, heading: str) -> tuple[int, int]:
    """The blocks under a heading (matched on its text, ignoring case): from the block
    after it up to the next heading of the same level or above (end excluded)."""
    wanted = heading.strip().casefold()
    children = list(fragment.children)
    for index, child in enumerate(children):
        level = _level(child)
        if level is not None and _text_of(child).strip().casefold() == wanted:
            end = index + 1
            while end < len(children):
                other = _level(children[end])
                if other is not None and other <= level:
                    break
                end += 1
            return index + 1, end
    raise OperationError(f"The heading “{heading}” is not in the page.")


def insert_blocks(
    page: Doc[Any], blocks: Sequence[Node], where: str = "end", heading: str = ""
) -> bytes | None:
    """Inserts blocks at the start, at the end, or at the end of a heading's section."""
    if not blocks:
        return None
    fragment = page.get(CONTENT, type=XmlFragment)
    if where == "start":
        index = 0
    elif where == "heading":
        index = section(fragment, heading)[1]
    else:
        index = len(fragment.children)

    def change() -> None:
        insert_nodes(fragment, index, blocks)

    _, update = _changes(page, change)
    return update


def replace_section(page: Doc[Any], heading: str, blocks: Sequence[Node]) -> bytes | None:
    """Replaces the blocks under a heading, the heading kept (#499)."""
    fragment = page.get(CONTENT, type=XmlFragment)
    start, end = section(fragment, heading)

    def change() -> None:
        del fragment.children[start:end]
        insert_nodes(fragment, start, blocks)

    _, update = _changes(page, change)
    return update


def check_tasks(page: Doc[Any], checked: bool, heading: str = "") -> tuple[int, bytes | None]:
    """Checks or unchecks the tasks of a page, or those under a heading."""
    fragment = page.get(CONTENT, type=XmlFragment)
    children = list(fragment.children)
    if heading:
        start, end = section(fragment, heading)
        children = children[start:end]
    found: list[XmlElement] = []

    def walk(element: Any) -> None:
        if isinstance(element, XmlElement):
            if element.tag == "taskItem":
                found.append(element)
            for child in element.children:
                walk(child)

    for child in children:
        walk(child)

    def change() -> int:
        changed = 0
        for item in found:
            if (item.attributes.get("checked") is True) != checked:
                item.attributes["checked"] = checked
                changed += 1
        return changed

    changed, update = _changes(page, change)
    return int(changed), update


# --- Attributes of a page ----------------------------------------------------------------


def set_values(
    root: Doc[Any],
    page_id: UUID,
    values: Mapping[str, object],
    members: Collection[str],
    user: UUID,
) -> bytes | None:
    """Sets property values of a page (not a database row): by property name or id;
    null empties. Raises `RowError` for a value that does not fit."""
    entry = _entry(root, page_id)
    columns = read_properties(root)

    def change() -> None:
        writer = PropertyWriter(root)
        for key, raw in values.items():
            column = find_column(columns, key)
            value = stored_value(writer, column, raw, members)
            name = PROP_PREFIX + column.id
            if value is None:
                if name in entry:
                    entry[name] = None
            else:
                entry[name] = value
        _stamp(entry, user)

    _, update = _changes(root, change)
    return update


def change_tags(
    root: Doc[Any],
    page_id: UUID,
    add: Sequence[str],
    remove: Sequence[str],
    user: UUID,
) -> bytes | None:
    """Adds tags by name (created if missing) and removes others (with their namesakes)."""
    entry = _entry(root, page_id)
    index = read_tags(root)
    by_name = {tag_key(t.name): t.id for t in index.tags}

    def change() -> None:
        tags = root.get(TAGS, type=Map)
        for name in add:
            cleaned = clean_tag_name(name)
            if not cleaned:
                continue
            tag_id = by_name.get(tag_key(cleaned))
            if tag_id is None:
                tag_id = uuid.uuid4()
                by_name[tag_key(cleaned)] = tag_id
                used = len(index.tags) + len(by_name)
                tags[str(tag_id)] = Map(
                    {
                        "name": cleaned,
                        "color": TAG_COLORS[used % len(TAG_COLORS)],
                        "createdAt": float(time.time() * 1000),
                    }
                )
            entry[f"{TAG_PREFIX}{tag_id}"] = True
        for name in remove:
            kept = by_name.get(tag_key(name))
            if kept is None:
                continue
            for raw, canonical in index.canonical.items():
                key = f"{TAG_PREFIX}{raw}"
                if canonical == kept and key in entry:
                    del entry[key]
        _stamp(entry, user)

    _, update = _changes(root, change)
    return update


def move_page(root: Doc[Any], page_id: UUID, parent: UUID | None) -> bytes | None:
    """Moves a page last under a folder or page (None: the root); never under itself. A note
    of the scratchpad or an item of the reading list becomes an ordinary page (ADR 0060)."""
    nodes = {n.id: n for n in read_tree(root)}
    if page_id not in nodes:
        raise OperationError("The page does not exist.")
    if parent is not None:
        if parent not in nodes or nodes[parent].trashed_at_ms is not None:
            raise OperationError("The folder does not exist.")
        # Only a real page or folder is a parent, not a template or synced content (#689).
        if nodes[parent].template or nodes[parent].kind == SYNCED_KIND:
            raise OperationError("A page can only go under a page or folder.")
        # Two moves at once may have formed a cycle: these parents have none.
        parents = effective_parents(list(nodes.values()))
        ancestor: UUID | None = parent
        while ancestor is not None:
            if ancestor == page_id:
                raise OperationError("A page cannot go under itself.")
            ancestor = parents[ancestor]
    last = max(
        (
            n.order
            for n in nodes.values()
            if n.parent_id == parent and n.id != page_id and n.trashed_at_ms is None
        ),
        default=None,
    )
    entry = _entry(root, page_id)

    def change() -> None:
        target = str(parent) if parent is not None else None
        if entry.get("parent") != target:
            entry["parent"] = target
        entry["order"] = order_after(last)
        for key in (SCRATCHPAD, SAVED_URL, SAVED_AT, READ_AT):
            if key in entry:
                del entry[key]

    _, update = _changes(root, change)
    return update


def trash_page(root: Doc[Any], page_id: UUID) -> bytes | None:
    entry = _entry(root, page_id)
    if entry.get("trashedAt") is not None:
        return None

    def change() -> None:
        entry["trashedAt"] = float(time.time() * 1000)

    _, update = _changes(root, change)
    return update
