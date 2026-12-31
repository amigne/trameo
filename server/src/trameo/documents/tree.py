"""Tree and tags, as stored in the root Yjs document of a workspace.

The schema is shared with `packages/workspace/src/schema.ts`: both sides must stay
identical. The client is authoritative over the content (CRDT). The server only reads
the tree (projection) and creates the initial state of a workspace.

    pages: Map<item_id, Map>   items of the tree (pages, folders…)
      kind       str           `page`, `folder` or a future type; missing = `page`
      parent     str | None    parent item, None at the root
      order      str           fractional order key among siblings
      title      Text          title (merged character by character)
      icon       str | None    emoji, "icon:<name>[:<color>]" (ADR 0011) or "file:<uuid>" (#22)
      cover      dict          cover image (#15, `covers.py`)
      description str          short text under the title (databases, #17)
      locked     True          read-only until unlocked (#4); absent = unlocked
      reviewAt   str           `YYYY-MM-DD`: review due on that day (#113)
      reviewEvery int          days between reviews (absent: one review)
      reviewOwner str          account reminded when the review is due
      aliases    list[str]     other names of the page (#4): search and `[[` links
      listView   dict          a folder's columns, sort and filters (#4, `listview.ts`)
      journal    str           `YYYY-MM-DD`: the page is that day's journal (#4)
      journalHome True         the folder where new journal pages go
      template   True          a template (ADR 0017); under a database, a row template
      templateParent str       the template it inherits from (ADR 0026)
      defaultTemplate str      folder or database: template of its new pages or rows
      contentTemplate str      database: template shown in its rows (#347, `row_template.py`)
      width      str           display width: `wide` or `full`; missing = `narrow`
      trashedAt  float | None  date moved to the trash, in ms since the Unix epoch
      eraseAt    float         empty item in the trash, erased for good by a client from
                               then (ms), unless restored (#460, `empty-items.ts`)
      createdAt  float         creation date, in ms
      tag:<id>   True          the page carries this tag (one key per tag)
      prop:<id>  Any           property value (ADR 0014, `properties.py`)
    tags: Map<tag_id, Map>
      name       str           shown name
      color      str           color name (`TAG_COLORS`)
      createdAt  float         creation date, in ms
    properties: Map<property_id, Map>   workspace properties (ADR 0014)
    collections: Map<collection_id, Map>   collections (ADR 0020): name, order, rules,
                                           match, sort, pages (manual list)
    synced: Map<sync_id, Map>   content of synced blocks (ADR 0028), one document each
      createdAt  float         creation date, in ms
      createdBy  str           account that created it
    meta: Map
      schema     float         schema version
"""

import re
import time
import unicodedata
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Final
from uuid import UUID

from pycrdt import Doc, Map, Text, XmlFragment

from trameo.blocks import write_fragment
from trameo.core.attributes import clean_aliases, is_day
from trameo.core.i18n import tr
from trameo.core.page_width import DEFAULT_PAGE_WIDTH, PageWidth
from trameo.core.planned import Cover, PlannedCollection, PlannedValue
from trameo.documents.covers import COVER
from trameo.documents.properties import MAX_TITLE, Losses, PropertyWriter

SCHEMA_VERSION = 2
PAGES = "pages"
TAGS = "tags"
META = "meta"
# Content documents of synced blocks (ADR 0028): not items of the tree.
SYNCED = "synced"
SYNCED_KIND = "synced"
# Date (ms) a synced content was removed by the clean-up (#35); its document is erased.
SYNCED_REMOVED_AT = "removedAt"
TAG_PREFIX = "tag:"
# Root entry key of a scratchpad note (#413): its reminder day, YYYY-MM-DD.
SCRATCHPAD = "scratchpad"
# Root entry keys of an item of the reading list (ADR 0060): the address of the web page, and
# when it was saved and read (ms; null: to read).
SAVED_URL = "savedUrl"
SAVED_AT = "savedAt"
READ_AT = "readAt"
MAX_SAVED_URL = 4000
# Who may read a page with AI (#112): "off", "local" (local models only); absent: every
# model. Inherited: the most restrictive of the page and its ancestors applies.
AI_ACCESS = "aiAccess"
AI_LEVELS = ("all", "local", "off")
TAG_COLORS = ("gray", "red", "orange", "yellow", "green", "blue", "purple", "pink")
# Field of the page document read by the editor (TipTap, Collaboration extension).
CONTENT = "content"
FIRST_ORDER = "a0"
# Bounds of the projection (the values come from clients).
MAX_ORDER = 128
MAX_ICON = 64
MAX_INSTANT = 253_402_300_799_000.0  # the end of 9999
MAX_KIND = 32
MAX_TAG_NAME = 60
MAX_DESCRIPTION = 2000


@dataclass(frozen=True, slots=True)
class PageNode:
    id: UUID
    parent_id: UUID | None
    order: str
    title: str
    icon: str | None
    trashed_at_ms: float | None
    kind: str = "page"
    # Raw ids, as written (see `TagIndex.resolve`).
    tag_ids: tuple[UUID, ...] = ()
    # A template (ADR 0017), or a row template under a database (#19).
    template: bool = False
    # Review due on that day (#113), and the account reminded.
    review_at: date | None = None
    review_owner: UUID | None = None
    # Reminder day of a scratchpad note (#413), at the root of a personal workspace.
    scratchpad_at: date | None = None
    # An item of the reading list (ADR 0060), at the root of a personal workspace.
    saved_url: str | None = None
    saved_at_ms: float | None = None
    # Its own AI setting (#112): "local", "off", or None (inherits).
    ai_access: str | None = None

    @property
    def reading(self) -> bool:
        """In the reading list: not in the trash, nor moved under another page."""
        return (
            self.saved_url is not None
            and self.saved_at_ms is not None
            and self.parent_id is None
            and self.trashed_at_ms is None
        )


@dataclass(frozen=True, slots=True)
class TagNode:
    id: UUID
    name: str
    color: str


@dataclass(frozen=True, slots=True)
class TagIndex:
    """Tags of a workspace, with namesakes merged.

    Two offline devices may each create a tag of the same name: the tag with the smallest
    id wins. Same rule as `packages/workspace/src/tags.ts`.
    """

    tags: list[TagNode]
    canonical: dict[UUID, UUID] = field(default_factory=dict)

    def resolve(self, ids: tuple[UUID, ...]) -> list[UUID]:
        """Tags of a page, without duplicates or deleted tags."""
        kept = (self.canonical.get(tag_id) for tag_id in ids)
        return list(dict.fromkeys(tag for tag in kept if tag is not None))


def _uuid(value: object) -> UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def _key(key: str) -> UUID | None:
    """The id an entry is stored under, in the one form the clients write: two forms of an
    id would give two items with the same one."""
    found = _uuid(key)
    return found if found is not None and str(found) == key else None


def _text(value: str) -> str:
    """Without the character PostgreSQL does not store."""
    return value.replace("\x00", "")


def _instant(value: object) -> float | None:
    """An instant in milliseconds, brought back into those a date can hold."""
    if not isinstance(value, int | float):
        return None
    return min(max(float(value), 0.0), MAX_INSTANT) if value == value else 0.0


def clean_tag_name(name: str) -> str:
    plain = unicodedata.normalize("NFC", _text(name))
    return re.sub(r"\s+", " ", plain).strip()[:MAX_TAG_NAME]


def tag_key(name: str) -> str:
    return clean_tag_name(name).lower()


def _tag_ids(entry: Map[Any]) -> tuple[UUID, ...]:
    ids: list[UUID] = []
    for key, value in entry.items():
        if value is True and key.startswith(TAG_PREFIX):
            tag_id = _uuid(key[len(TAG_PREFIX) :])
            if tag_id is not None:
                ids.append(tag_id)
    return tuple(sorted(ids, key=str))


def read_tags(doc: Doc[Any]) -> TagIndex:
    """Reads the tags, ignoring malformed entries and merging namesakes."""
    raw: list[TagNode] = []
    for key, entry in doc.get(TAGS, type=Map).items():
        tag_id = _key(key)
        if tag_id is None or not isinstance(entry, Map):
            continue
        name = entry.get("name")
        color = entry.get("color")
        cleaned = clean_tag_name(name) if isinstance(name, str) else ""
        if not cleaned:
            continue
        raw.append(TagNode(tag_id, cleaned, color if color in TAG_COLORS else "gray"))
    kept: dict[str, TagNode] = {}
    canonical: dict[UUID, UUID] = {}
    for tag in sorted(raw, key=lambda t: str(t.id)):
        first = kept.setdefault(tag_key(tag.name), tag)
        canonical[tag.id] = first.id
    return TagIndex(list(kept.values()), canonical)


def read_tree(doc: Doc[Any]) -> list[PageNode]:
    """Reads the tree, ignoring malformed entries (the document comes from clients)."""
    pages = doc.get(PAGES, type=Map)
    nodes: list[PageNode] = []
    for key, entry in pages.items():
        page_id = _key(key)
        if page_id is None or not isinstance(entry, Map):
            continue
        title = entry.get("title")
        order = entry.get("order")
        icon = entry.get("icon")
        trashed = entry.get("trashedAt")
        kind = entry.get("kind")
        nodes.append(
            PageNode(
                id=page_id,
                parent_id=_uuid(entry.get("parent")),
                order=_text(order)[:MAX_ORDER] if isinstance(order, str) else "",
                title=_text(str(title)[:MAX_TITLE]) if isinstance(title, Text) else "",
                icon=_text(icon)[:MAX_ICON] if isinstance(icon, str) else None,
                trashed_at_ms=_instant(trashed),
                kind=(_text(kind)[:MAX_KIND] if isinstance(kind, str) else "") or "page",
                tag_ids=_tag_ids(entry),
                template=entry.get("template") is True,
                review_at=_day(entry.get("reviewAt")),
                review_owner=_uuid(entry.get("reviewOwner")),
                scratchpad_at=_day(entry.get(SCRATCHPAD)),
                saved_url=_saved_url(entry.get(SAVED_URL)),
                saved_at_ms=_instant(entry.get(SAVED_AT)),
                ai_access=_ai_access(entry.get(AI_ACCESS)),
            )
        )
    return nodes


def _saved_url(value: object) -> str | None:
    kept = isinstance(value, str) and 0 < len(value) <= MAX_SAVED_URL
    return _text(str(value)) if kept else None


def _ai_access(value: object) -> str | None:
    return value if value in ("local", "off") else None


def ai_levels(nodes: list[PageNode], parents: dict[UUID, UUID | None]) -> dict[UUID, str]:
    """The AI level of each page (#112): the most restrictive of its own and its
    ancestors' settings ("off" > "local" > "all"), with the parents of `effective_parents`."""
    own = {node.id: node.ai_access or "all" for node in nodes}
    found: dict[UUID, str] = {}

    def level(start: UUID) -> str:
        path: list[UUID] = []
        current: UUID | None = start
        while current is not None and current not in found:
            path.append(current)
            current = parents.get(current)
        inherited = found[current] if current is not None else "all"
        for visited in reversed(path):
            mine = own.get(visited, "all")
            inherited = max(inherited, mine, key=AI_LEVELS.index)
            found[visited] = inherited
        return found[start]

    for node in nodes:
        level(node.id)
    return found


def _day(value: object) -> date | None:
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _live_synced(entry: object) -> bool:
    """A registered synced content not removed by the clean-up (#35)."""
    return isinstance(entry, Map) and SYNCED_REMOVED_AT not in entry


def read_synced(doc: Doc[Any]) -> list[PageNode]:
    """Content documents of the synced blocks (ADR 0028), as nodes of kind `synced` at
    the root: projected with the tree, they are authorized like its pages. A content
    removed by the clean-up (#35) is not."""
    nodes: list[PageNode] = []
    for key, entry in doc.get(SYNCED, type=Map).items():
        sync_id = _key(key)
        if sync_id is None or not _live_synced(entry):
            continue
        nodes.append(PageNode(sync_id, None, "", "", None, None, kind=SYNCED_KIND))
    return nodes


def projected_nodes(doc: Doc[Any]) -> list[PageNode]:
    """What the projection of a root document holds: the tree, then the synced contents.
    An id present in both is kept as an item of the tree."""
    tree = read_tree(doc)
    ids = {node.id for node in tree}
    return tree + [node for node in read_synced(doc) if node.id not in ids]


def page_in_tree(doc: Doc[Any], page_id: UUID) -> bool:
    """True if the tree (root document of a workspace) holds this page, or this synced
    content (ADR 0028)."""
    return str(page_id) in doc.get(PAGES, type=Map) or _live_synced(
        doc.get(SYNCED, type=Map).get(str(page_id))
    )


def mark_synced_removed(doc: Doc[Any], sync_ids: Iterable[UUID], now_ms: float) -> bytes:
    """Marks synced contents as removed by the clean-up (#35): their entry stays, so that a
    place restored later says the content was removed rather than "another workspace".
    Returns the update (empty when nothing changed)."""
    before = doc.get_state()
    contents = doc.get(SYNCED, type=Map)
    changed = False
    with doc.transaction():
        for sync_id in sync_ids:
            entry = contents.get(str(sync_id))
            if isinstance(entry, Map) and _live_synced(entry):
                entry[SYNCED_REMOVED_AT] = float(now_ms)
                changed = True
    return doc.get_update(before) if changed else b""


# Ancestors looked at above a page: no real tree goes that deep, and a longer chain would
# cost its length again for each of its pages.
MAX_ANCESTORS: Final = 256


def ancestors_of(nodes: Mapping[UUID, PageNode], page_id: UUID) -> list[UUID]:
    """The pages above a page, the nearest first (`MAX_ANCESTORS` at most)."""
    out: dict[UUID, None] = {}
    current = nodes[page_id].parent_id if page_id in nodes else None
    while current is not None and current not in out and len(out) < MAX_ANCESTORS:
        out[current] = None
        current = nodes[current].parent_id if current in nodes else None
    return list(out)


def pages_under(scope: UUID, parents: Mapping[UUID, UUID | None]) -> set[UUID]:
    """`scope` and the pages below it, with the parents of `effective_parents`."""
    children: dict[UUID | None, list[UUID]] = {}
    for page, parent in parents.items():
        children.setdefault(parent, []).append(page)
    found = {scope}
    todo = [scope]
    while todo:
        below = children.get(todo.pop(), [])
        found.update(below)
        todo.extend(below)
    return found


def in_trash(nodes: list[PageNode], parents: dict[UUID, UUID | None]) -> set[UUID]:
    """The pages in the trash themselves or under a trashed ancestor (#549), with the
    parents of `effective_parents` (no cycles)."""
    trashed = {node.id for node in nodes if node.trashed_at_ms is not None}
    found: dict[UUID, bool] = {}
    for start in parents:
        path: list[UUID] = []
        current: UUID | None = start
        while current is not None and current not in found:
            if current in trashed:
                found[current] = True
                break
            path.append(current)
            current = parents[current]
        verdict = current is not None and found[current]
        for visited in path:
            found[visited] = verdict
    return {page for page, inside in found.items() if inside}


def effective_parents(nodes: list[PageNode]) -> dict[UUID, UUID | None]:
    """Parent kept for each page, without cycles or missing parents.

    Two simultaneous moves may form a cycle (A under B while B goes under A). It is
    broken deterministically: the page of the cycle with the smallest id goes up to the
    root. Same rule as `packages/workspace/src/tree.ts`.
    """
    parents: dict[UUID, UUID | None] = {}
    known = {node.id for node in nodes}
    for node in nodes:
        parents[node.id] = node.parent_id if node.parent_id in known else None
    state: dict[UUID, int] = {}  # 1 = being visited, 2 = done
    for start in sorted(parents, key=str):
        path: list[UUID] = []
        current: UUID | None = start
        while current is not None and state.get(current) is None:
            state[current] = 1
            path.append(current)
            current = parents[current]
        if current is not None and state.get(current) == 1:
            cycle = path[path.index(current) :]
            parents[min(cycle, key=str)] = None
        for visited in path:
            state[visited] = 2
    return parents


def initial_workspace(now_ms: float | None = None) -> tuple[UUID, bytes, bytes]:
    """Initial state of a workspace: a welcome page.

    Returns (page id, update of the root document, update of the page's
    document).
    """
    page_id = uuid.uuid4()
    created = now_ms if now_ms is not None else time.time() * 1000

    root: Doc[Any] = Doc()
    root.get(META, type=Map)["schema"] = float(SCHEMA_VERSION)
    root.get(PAGES, type=Map)[str(page_id)] = Map(
        {
            "kind": "page",
            "parent": None,
            "order": FIRST_ORDER,
            "title": Text(tr("Welcome")),
            "icon": "👋",
            "trashedAt": None,
            "createdAt": float(created),
        }
    )

    page: Doc[Any] = Doc()
    write_fragment(page.get(CONTENT, type=XmlFragment), welcome())
    return page_id, root.get_update(), page.get_update()


def _p(*runs: str | dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "paragraph",
        "content": [{"type": "text", "text": r} if isinstance(r, str) else r for r in runs],
    }


def _bold(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text, "marks": [{"type": "bold"}]}


def _task(text: str, *, checked: bool = False) -> dict[str, Any]:
    return {"type": "taskItem", "attrs": {"checked": checked}, "content": [_p(text)]}


def welcome() -> dict[str, Any]:
    """The welcome page, as ProseMirror JSON (core blocks only), in the current language."""
    return {
        "type": "doc",
        "content": [
            _p(
                tr(
                    "Trameo saves your notes on this device and syncs them with the server. "
                    "You can write offline: everything merges when the network is back."
                )
            ),
            {
                "type": "callout",
                "attrs": {"tone": "tip"},
                "content": [
                    _p(
                        tr("Type "),
                        _bold("/"),
                        tr(
                            " to insert a block: heading, list, tasks, code, callout… "
                            "Select text to format it."
                        ),
                    )
                ],
            },
            {
                "type": "heading",
                "attrs": {"level": 2},
                "content": [{"type": "text", "text": tr("Getting started")}],
            },
            {
                "type": "taskList",
                "content": [
                    _task(tr("Open this page"), checked=True),
                    _task(tr("Create a page with the + button of the sidebar")),
                    _task(tr("Drag a block by its ⋮⋮ handle to move it")),
                ],
            },
            {
                "type": "bulletList",
                "content": [
                    {"type": "listItem", "content": [_p(line)]}
                    for line in (
                        tr("Drag and drop pages to sort or nest them."),
                        tr("A deleted page goes to the trash, where you can restore it."),
                    )
                ],
            },
        ],
    }


# --- Items added by the server (import) -----------------------------------------------

_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def _integer_length(head: str) -> int:
    if "a" <= head <= "z":
        return ord(head) - ord("a") + 2
    if "A" <= head <= "Z":
        return ord("Z") - ord(head) + 2
    raise ValueError(f"invalid order key: {head!r}")


def _increment_integer(integer: str) -> str | None:
    head, digits = integer[0], list(integer[1:])
    for i in range(len(digits) - 1, -1, -1):
        value = _DIGITS.index(digits[i]) + 1
        if value == len(_DIGITS):
            digits[i] = _DIGITS[0]
            continue
        digits[i] = _DIGITS[value]
        return head + "".join(digits)
    if head == "Z":
        return "a" + _DIGITS[0]
    if head == "z":
        return None
    following = chr(ord(head) + 1)
    if following > "a":
        digits.append(_DIGITS[0])
    else:
        digits.pop()
    return following + "".join(digits)


def order_after(key: str | None) -> str:
    """Order key placed after `key`, like `generateKeyBetween(key, null)` of the client's
    `fractional-indexing` library."""
    if not key:
        return FIRST_ORDER
    try:
        integer = key[: _integer_length(key[0])]
        if any(c not in _DIGITS for c in integer[1:]) or len(integer) != _integer_length(key[0]):
            raise ValueError(key)
        following = _increment_integer(integer)
    except ValueError:
        return FIRST_ORDER
    # Beyond "z…", the library would add a fractional part: start again from the given
    # key, which is enough to sort after it.
    return following if following is not None else key + "V"


@dataclass(frozen=True, slots=True)
class NewItem:
    """Item to add to the tree. `parent_id` None: under the parent of the addition."""

    id: UUID
    kind: str
    title: str
    parent_id: UUID | None = None
    icon: str | None = None
    created_ms: float | None = None
    edited_ms: float | None = None
    tags: tuple[str, ...] = ()
    properties: tuple[PlannedValue, ...] = ()
    cover: Cover | None = None
    description: str = ""
    # Display width; None: the default given to `add_items`.
    width: PageWidth | None = None
    # A page template (ADR 0017), kept out of the tree by the clients.
    template: bool = False
    # Other names of the page (#4).
    aliases: tuple[str, ...] = ()
    # The day this page is the journal of (#4), `YYYY-MM-DD`.
    journal: str | None = None


def add_items(
    doc: Doc[Any],
    items: list[NewItem],
    under: UUID | None,
    tag_colors: dict[str, str] | None = None,
    collections: list[PlannedCollection] | None = None,
    created_by: UUID | None = None,
    synced: Sequence[UUID] = (),
    default_width: PageWidth = DEFAULT_PAGE_WIDTH,
    losses: Losses | None = None,
) -> bytes:
    """Adds items to a workspace's tree, in the order of the list, and returns the
    matching update (for the hub to broadcast).

    Items without a parent go under `under` (None: at the root), after the existing
    items. Tags are matched by name, and created if they do not exist, with their color
    from `tag_colors` (gray otherwise); an existing tag keeps its own. `synced` are the
    contents of synced blocks the items show (ADR 0028).
    `default_width`: the width of the pages that have none (#1039).
    `losses` receives what the properties could not hold.
    """
    colors = {tag_key(name): color for name, color in (tag_colors or {}).items()}
    before = doc.get_state()
    pages = doc.get(PAGES, type=Map)
    tags = doc.get(TAGS, type=Map)
    now = time.time() * 1000
    last: dict[UUID | None, str | None] = {}
    for node in read_tree(doc):
        if node.parent_id == under and node.order > (last.get(under) or ""):
            last[under] = node.order
    known = {tag_key(t.name): t.id for t in read_tags(doc).tags}
    with doc.transaction(origin="import"):
        properties = PropertyWriter(doc, losses)

        def tag_named(name: str) -> UUID | None:
            cleaned = clean_tag_name(name)
            if not cleaned:
                return None
            tag_id = known.get(tag_key(cleaned))
            if tag_id is None:
                tag_id = uuid.uuid4()
                known[tag_key(cleaned)] = tag_id
                color = colors.get(tag_key(cleaned))
                tags[str(tag_id)] = Map(
                    {
                        "name": cleaned,
                        "color": color if color in TAG_COLORS else "gray",
                        "createdAt": float(now),
                    }
                )
            return tag_id

        for item in items:
            parent = item.parent_id if item.parent_id is not None else under
            order = order_after(last.get(parent))
            last[parent] = order
            entry: dict[str, Any] = {
                "kind": item.kind,
                "parent": str(parent) if parent is not None else None,
                "order": order,
                "title": Text(item.title),
                "icon": item.icon,
                "trashedAt": None,
                "createdAt": float(item.created_ms if item.created_ms is not None else now),
            }
            # The account that added the items (ADR 0022): an import, by whoever started it.
            if created_by is not None:
                entry["createdBy"] = str(created_by)
            if item.edited_ms is not None:
                entry["editedAt"] = float(item.edited_ms)
            for name in item.tags:
                tag_id = tag_named(name)
                if tag_id is not None:
                    entry[f"{TAG_PREFIX}{tag_id}"] = True
            entry.update(properties.values(list(item.properties)))
            if item.cover is not None:
                entry[COVER] = item.cover.as_json()
            if item.description.strip():
                entry["description"] = item.description[:MAX_DESCRIPTION]
            aliases = clean_aliases(list(item.aliases))
            if aliases:
                entry["aliases"] = aliases
            if item.journal is not None and is_day(item.journal):
                entry["journal"] = item.journal
            if item.width is not None:
                entry["width"] = item.width
            elif item.kind == "page" and not item.template and default_width != "narrow":
                entry["width"] = default_width
            if item.template:
                entry["template"] = True
            pages[str(item.id)] = Map(entry)
        _write_collections(doc, collections or [], properties, tag_named)
        contents = doc.get(SYNCED, type=Map)
        for sync_id in synced:
            fields: dict[str, Any] = {"createdAt": float(now)}
            if created_by is not None:
                fields["createdBy"] = str(created_by)
            contents[str(sync_id)] = Map(fields)
    return doc.get_update(before)


COLLECTIONS = "collections"
_BUILT_IN_COLUMNS = ("title", "createdAt")


def _write_collections(
    doc: Doc[Any],
    collections: list[PlannedCollection],
    properties: PropertyWriter,
    tag_named: Callable[[str], UUID | None],
) -> None:
    """Collections of an import (ADR 0020, `packages/workspace/src/collections.ts`), after
    the existing ones. Tags and properties are matched by name, created when missing."""
    target = doc.get(COLLECTIONS, type=Map)
    last: str | None = None
    for entry in target.values():
        order = entry.get("order") if isinstance(entry, Map) else None
        if isinstance(order, str) and (last is None or order > last):
            last = order
    for collection in collections:
        rules: list[dict[str, Any]] = []
        for rule in collection.rules[:20]:
            out: dict[str, Any] = {"op": rule.op}
            if rule.column in _BUILT_IN_COLUMNS:
                out["property"] = rule.column
            elif rule.column == "tags":
                out["property"] = "tags"
                if rule.value is not None:
                    tag_id = tag_named(str(rule.value))
                    if tag_id is None:
                        continue
                    rule = replace(rule, value=str(tag_id))
            else:
                property_id = properties.property(rule.column, rule.property_type or "text")
                if property_id is None:
                    continue
                out["property"] = property_id
            if rule.value is not None:
                out["value"] = rule.value
            rules.append(out)
        last = order_after(last)
        fields: dict[str, Any] = {
            "name": collection.name.strip()[:80] or tr("Unnamed"),
            "order": last,
            "rules": rules,
            "pages": Map({str(page): True for page in collection.pages}),
        }
        if collection.match == "any":
            fields["match"] = "any"
        target[str(uuid.uuid4())] = Map(fields)


def tree_of(doc: Doc[Any], kept: Collection[UUID]) -> Doc[Any]:
    """A copy of the root document `doc` whose tree holds only the items `kept`: what
    reads the tree (rows of databases, titles, relations, rollups) then sees no other item
    (a model reads a database, #697). `doc` is unchanged."""
    copy: Doc[Any] = Doc()
    copy.apply_update(doc.get_update())
    pages = copy.get(PAGES, type=Map)
    for key in [k for k in pages if _uuid(k) not in kept]:
        del pages[key]
    return copy
