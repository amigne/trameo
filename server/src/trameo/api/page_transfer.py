"""Moving or copying pages to another workspace (#414, ADR 0052).

The pages (with their subpages, and the rows of a database) are written again in the
destination under new ids, since an id belongs for good to the first workspace that held
it (ADR 0006). Their documents are copied as they are, so that comment anchors (relative
positions into the page) stay valid, then every id of the copied items, synced contents
and files is rewritten in them. Attached files get a new record in the destination; their
content is stored once.

What follows the pages: content, title, icon, cover, properties (matched by name in the
destination, created there otherwise), tags (same), attachments, comments, synced blocks
(copied: no longer synced with the pages left behind), the rows of a database; on a move,
also the lock and the review date. What does not: history (the copies start from the
current state), watchers, automations bound to the pages. The creation date is the date of
the move.

A move then deletes the pages for good from the source workspace and rewrites the links
that pages left there had to them. Writing follows the order of the imports: files,
documents, then the root document (the tree), so that no link is ever left dangling.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID, uuid4

from pycrdt import Doc, Map

from trameo.comments.document import PREFIX as COMMENTS_PREFIX
from trameo.documents.properties import (
    COMPUTED_TYPES,
    PROP_PREFIX,
    PROPERTIES,
    SELECT_TYPES,
    clean_property_name,
)
from trameo.documents.tree import (
    AI_ACCESS,
    PAGES,
    SYNCED,
    TAG_PREFIX,
    TAGS,
    PageNode,
    ai_levels,
    clean_tag_name,
    effective_parents,
    order_after,
    read_tags,
    read_tree,
    tag_key,
)
from trameo.transfer.workspace_archive import (
    ROOT_TYPES,
    encode_doc,
    encode_value,
    mentioned_ids,
    remap,
    remap_in_place,
    remapped_update,
    set_encoded,
)
from trameo.workspaces.service import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

Mode = Literal["move", "copy"]
# A document without anything, as an update.
_NOTHING = b"\x00\x00"
DATABASE = "database"
# A bound on one request: the copy is done while the request waits.
MAX_ITEMS = 2000
# Root entry keys never carried over: set anew, or proper to the source workspace.
NOT_CARRIED = frozenset(
    {"parent", "order", "trashedAt", "eraseAt", "createdAt", "createdBy", "editedAt", "editedBy"}
    | {"journal", "journalHome", "scratchpad"}
)
# A copy leaves the original's lock and review date to it, as a duplicate does (#44).
NOT_COPIED = NOT_CARRIED | {"locked", "reviewAt", "reviewEvery", "reviewOwner"}
# Keys naming another item (a row template): kept only if that item comes along.
ITEM_KEYS = ("defaultTemplate", "templateParent", "contentTemplate")


class TransferError(ValueError):
    """The transfer cannot be done; `code` names the reason for the client."""

    def __init__(self, message: str, code: str = "transfer_refused") -> None:
        super().__init__(message)
        self.code = code


@dataclass(slots=True)
class Selection:
    """The items carried over, parents before children."""

    items: list[PageNode]
    # The items chosen (none of them under another one), in their order.
    tops: list[UUID]
    # Rows chosen without their database: their values are in that database's document.
    rows_alone: dict[UUID, UUID] = field(default_factory=dict)

    @property
    def ids(self) -> list[UUID]:
        return [node.id for node in self.items]

    def of_kind(self, kind: str) -> list[UUID]:
        return [node.id for node in self.items if node.kind == kind]


def select_items(nodes: Iterable[PageNode], chosen: Iterable[UUID]) -> Selection:
    """The chosen items and everything under them that is not in the trash. Raises
    `TransferError` for an unknown item, one in the trash, or too many items."""
    by_id = {node.id: node for node in nodes}
    children: dict[UUID | None, list[PageNode]] = {}
    for node in by_id.values():
        children.setdefault(node.parent_id, []).append(node)
    for siblings in children.values():
        siblings.sort(key=lambda n: (n.order, str(n.id)))

    # Each item looked at once, however deep the tree and however many are chosen.
    parents = effective_parents(list(by_id.values()))
    known: dict[UUID, tuple[bool, bool]] = {}

    def above(item_id: UUID) -> tuple[bool, bool]:
        """Whether an item, or one above it, is in the trash, and is chosen."""
        path: list[UUID] = []
        current: UUID | None = item_id
        while current is not None and current not in known:
            path.append(current)
            current = parents.get(current)
        trashed, chosen = known[current] if current is not None else (False, False)
        for step in reversed(path):
            trashed = trashed or by_id[step].trashed_at_ms is not None
            chosen = chosen or step in chosen_set
            known[step] = (trashed, chosen)
        return known[item_id]

    wanted = list(dict.fromkeys(chosen))
    chosen_set = set(wanted)
    for item_id in wanted:
        found = by_id.get(item_id)
        if found is None or found.kind == SYNCED:
            raise TransferError("The page does not exist.", "page_not_found")
        if above(item_id)[0]:
            raise TransferError("A page in the trash cannot be moved.", "page_trashed")
    tops = [i for i in wanted if (up := parents.get(i)) is None or not above(up)[1]]

    items: list[PageNode] = []
    waiting = [by_id[top] for top in reversed(tops)]
    seen: set[UUID] = set()
    while waiting:
        node = waiting.pop()
        if node.id in seen:
            continue
        seen.add(node.id)
        items.append(node)
        if len(items) > MAX_ITEMS:
            raise TransferError("Too many pages to move at once.", "too_many_pages")
        waiting += [c for c in reversed(children.get(node.id, [])) if c.trashed_at_ms is None]
    rows_alone = {
        top: parent
        for top in tops
        if (parent := by_id[top].parent_id) is not None
        and parent in by_id
        and by_id[parent].kind == DATABASE
    }
    return Selection(items, tops, rows_alone)


def check_destination(nodes: Iterable[PageNode], parent: UUID | None) -> None:
    """A page or a folder of the destination, not in the trash; None: its root."""
    if parent is None:
        return
    by_id = {node.id: node for node in nodes}
    node = by_id.get(parent)
    if node is None or node.kind not in ("page", "folder") or node.template:
        raise TransferError("The destination does not exist.", "destination_not_found")
    seen: set[UUID] = set()
    current: PageNode | None = node
    while current is not None and current.id not in seen:
        if current.trashed_at_ms is not None:
            raise TransferError("The destination is in the trash.", "destination_trashed")
        if current.kind == DATABASE:
            raise TransferError("The destination does not exist.", "destination_not_found")
        seen.add(current.id)
        current = by_id.get(current.parent_id) if current.parent_id else None


# --------------------------------------------------------------------------- documents


def copy_document(source: Doc[Any], ids: Mapping[str, str]) -> Doc[Any]:
    """A copy of a document with its items as they are, the ids of `ids` rewritten."""
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    present = set(doc.keys())
    with doc.transaction():
        for name, kind in ROOT_TYPES.items():
            if name in present:
                remap_in_place(doc.get(name, type=kind), ids)
    return doc


def keep_rows(database: Doc[Any], kept: set[str]) -> None:
    """Leaves in a database document only the values of the rows in `kept`."""
    rows = database.get(PAGES, type=Map)
    with database.transaction():
        for key in list(rows.keys()):
            if key not in kept:
                del rows[key]


# ------------------------------------------------------------------------- root entries


@dataclass(slots=True)
class _Property:
    """Where a property of the source goes in the destination."""

    id: str
    options: dict[str, str]
    kind: str


def _entries(doc: Doc[Any], name: str) -> dict[str, Map[Any]]:
    return {k: v for k, v in doc.get(name, type=Map).items() if isinstance(v, Map)}


def _name(entry: Map[Any]) -> str:
    raw = entry.get("name")
    return clean_property_name(raw) if isinstance(raw, str) else ""


def _last_order(entries: Iterable[Map[Any]]) -> str | None:
    orders = [o for e in entries if isinstance(o := e.get("order"), str)]
    return max(orders) if orders else None


class _RootWriter:
    """Writes the carried entries into the destination root document, matching tags and
    properties by name and creating the missing ones."""

    def __init__(self, dest: Doc[Any], ids: Mapping[str, str], user: UUID, now_ms: float):
        self.dest = dest
        self.ids = ids
        self.user = str(user)
        self.now_ms = now_ms
        self.properties: dict[tuple[int, str], _Property | None] = {}
        self.tags: dict[str, str] = {}
        self._tag_ids: dict[str, str] = {}
        self._tag_names: dict[str, str] = {}
        for tag in read_tags(dest).tags:
            self._tag_ids[str(tag.id)] = str(tag.id)
            self._tag_names.setdefault(tag_key(tag.name), str(tag.id))
        # The properties of the destination, by (type, name), kept up to date as they are
        # created: reading them all again for each one would be slow.
        self._existing = _entries(dest, PROPERTIES)
        self._by_name: dict[tuple[object, str], str] = {}
        for pid, entry in sorted(self._existing.items()):
            self._by_name.setdefault((entry.get("type"), _name(entry).casefold()), pid)
        self._last_property = _last_order(self._existing.values())

    # Properties: by id when the destination has it with the same type, then by name and
    # type, else created (same id when free) with its options.
    def property(self, defs: Mapping[str, Map[Any]], prop_id: str) -> _Property | None:
        key = (id(defs), prop_id)
        if key not in self.properties:
            self.properties[key] = self._match(defs.get(prop_id), prop_id)
        return self.properties[key]

    def _match(self, entry: Map[Any] | None, prop_id: str) -> _Property | None:
        if entry is None:
            return None
        kind, name = entry.get("type"), _name(entry)
        if not isinstance(kind, str) or not name or kind in COMPUTED_TYPES:
            return None
        props = self.dest.get(PROPERTIES, type=Map)
        existing = self._existing
        target = existing.get(prop_id)
        target_id: str | None
        if target is None or target.get("type") != kind:
            target_id = self._by_name.get((kind, name.casefold()))
        else:
            target_id = prop_id
        if target_id is None:
            target_id = prop_id if prop_id not in existing else str(uuid4())
            encoded = encode_value(entry)
            fields = encoded["map"]
            self._last_property = order_after(self._last_property)
            fields["order"] = {"value": self._last_property}
            relation = fields.get("relationTo", {}).get("value")
            if isinstance(relation, str) and relation.lower() not in self.ids:
                del fields["relationTo"]
            set_encoded(props, target_id, remap(encoded, self.ids))
            existing[target_id] = props[target_id]
            self._by_name.setdefault((kind, name.casefold()), target_id)
            return _Property(target_id, {}, kind)
        options: dict[str, str] = {}
        if kind in SELECT_TYPES:
            options = self._options(entry, existing[target_id])
        return _Property(target_id, options, kind)

    @staticmethod
    def _options(source: Map[Any], target: Map[Any]) -> dict[str, str]:
        """Options of a matched select property: by name, the missing ones added."""
        theirs = source.get("options")
        if not isinstance(theirs, Map):
            return {}
        ours = target.get("options")
        if not isinstance(ours, Map):
            target["options"] = Map()
            ours = target["options"]
        by_name = {_name(e).casefold(): oid for oid, e in ours.items() if isinstance(e, Map)}
        last = _last_order(e for e in ours.values() if isinstance(e, Map))
        taken = set(ours.keys())
        mapping: dict[str, str] = {}
        for option_id, entry in theirs.items():
            if not isinstance(entry, Map) or not _name(entry):
                continue
            found = by_name.get(_name(entry).casefold())
            if found is None:
                found = option_id if option_id not in taken else str(uuid4())
                taken.add(found)
                encoded = encode_value(entry)
                last = order_after(last)
                encoded["map"]["order"] = {"value": last}
                set_encoded(ours, found, encoded)
                by_name[_name(entry).casefold()] = found
            mapping[option_id] = found
        return mapping

    def value(self, prop: _Property, value: Any) -> Any:
        if prop.kind == "select" and isinstance(value, str):
            return prop.options.get(value, value)
        if prop.kind == "multiSelect" and isinstance(value, list):
            return [prop.options.get(v, v) if isinstance(v, str) else v for v in value]
        return remap(value, self.ids)

    # Tags: by id, then by name, else created with the same id.
    def tag(self, source_tags: Mapping[str, Map[Any]], tag_id: str) -> str | None:
        if tag_id in self.tags:
            return self.tags[tag_id]
        entry = source_tags.get(tag_id)
        raw = entry.get("name") if entry is not None else None
        name = clean_tag_name(raw) if isinstance(raw, str) else ""
        if not name:
            return None
        found = self._tag_ids.get(tag_id) or self._tag_names.get(tag_key(name))
        if found is None:
            tags = self.dest.get(TAGS, type=Map)
            color = entry.get("color") if entry is not None else None
            tags[tag_id] = Map(
                {"name": name, "color": color if isinstance(color, str) else "gray"}
                | {"createdAt": self.now_ms}
            )
            found = tag_id
            self._tag_ids[tag_id] = self._tag_names[tag_key(name)] = tag_id
        self.tags[tag_id] = found
        return found


def write_entries(
    source: Doc[Any],
    dest: Doc[Any],
    selection: Selection,
    ids: Mapping[str, str],
    parent: UUID | None,
    user: UUID,
    mode: Mode,
    *,
    synced: Iterable[str] = (),
    row_values: Mapping[UUID, tuple[Mapping[str, Map[Any]], Map[Any] | None]] | None = None,
    now_ms: float | None = None,
) -> bytes | None:
    """Writes the carried items into the destination root document; returns the update.

    `row_values` gives, for each row carried without its database, the columns of that
    database and the row's values there: they become properties of the page.
    """
    now = float(time.time() * 1000) if now_ms is None else now_ms
    writer = _RootWriter(dest, ids, user, now)
    skipped = NOT_CARRIED if mode == "move" else NOT_COPIED
    source_pages = _entries(source, PAGES)
    source_props = _entries(source, PROPERTIES)
    source_tags = _entries(source, TAGS)
    dest_pages = dest.get(PAGES, type=Map)
    dest_nodes = read_tree(dest)
    siblings = [n for n in dest_nodes if n.parent_id == parent and n.trashed_at_ms is None]
    order = max((n.order for n in siblings), default=None)
    carried_databases = set(selection.of_kind(DATABASE))
    row_values = row_values or {}
    # The AI access each item has where it is now, inherited from its folders included:
    # it goes along, never less restricted than it was (#734).
    source_nodes = read_tree(source)
    levels = ai_levels(source_nodes, effective_parents(source_nodes))

    before = dest.get_state()
    baseline = dest.get_update(before)
    with dest.transaction(origin="transfer"):
        for node in selection.items:
            entry = source_pages.get(str(node.id))
            if entry is None:
                continue
            dest_pages[ids[str(node.id)]] = Map()
            fresh: Map[Any] = dest_pages[ids[str(node.id)]]
            in_database = node.parent_id in carried_databases
            for key, value in entry.items():
                if key in skipped:
                    continue
                if key.startswith(TAG_PREFIX):
                    tag = writer.tag(source_tags, key[len(TAG_PREFIX) :]) if value is True else None
                    if tag is not None:
                        fresh[TAG_PREFIX + tag] = True
                elif key.startswith(PROP_PREFIX):
                    if in_database or node.id in row_values:
                        continue
                    prop = writer.property(source_props, key[len(PROP_PREFIX) :])
                    if prop is not None:
                        fresh[PROP_PREFIX + prop.id] = writer.value(prop, value)
                elif key in ITEM_KEYS:
                    mapped = ids.get(str(value).lower()) if isinstance(value, str) else None
                    if mapped is not None:
                        fresh[key] = mapped
                elif isinstance(value, Map) or not isinstance(
                    value, str | int | float | bool | list | dict | type(None)
                ):
                    set_encoded(fresh, key, remap(encode_value(value), ids))
                else:
                    fresh[key] = remap(value, ids)
            if levels.get(node.id, "all") != "all":
                fresh[AI_ACCESS] = levels[node.id]
            if node.id in row_values:
                columns, values = row_values[node.id]
                for key, value in values.items() if values is not None else ():
                    if not key.startswith(PROP_PREFIX):
                        continue
                    prop = writer.property(columns, key[len(PROP_PREFIX) :])
                    if prop is not None:
                        fresh[PROP_PREFIX + prop.id] = writer.value(prop, value)
            if node.id in selection.tops:
                order = order_after(order)
                fresh["parent"] = str(parent) if parent is not None else None
                fresh["order"] = order
            else:
                fresh["parent"] = ids.get(str(node.parent_id)) if node.parent_id else None
                fresh["order"] = node.order or order_after(None)
            fresh["trashedAt"] = None
            fresh["createdAt"] = now
            fresh["createdBy"] = str(user)
        registry = dest.get(SYNCED, type=Map)
        for old in synced:
            registry[ids[old]] = Map({"createdAt": now, "createdBy": str(user)})
    update = dest.get_update(before)
    return update if update != baseline else None


def clear_source(
    source: Doc[Any], selection: Selection, item_ids: Mapping[str, str]
) -> bytes | None:
    """After a move: the carried items deleted for good from the source root document, and
    what pointed to them there (a relation value, a template) pointing to their copies."""
    before = source.get_state()
    baseline = source.get_update(before)
    pages = source.get(PAGES, type=Map)
    present = set(source.keys())
    with source.transaction(origin="transfer"):
        for item_id in selection.ids:
            if str(item_id) in pages:
                del pages[str(item_id)]
        for name, kind in ROOT_TYPES.items():
            if name in present:
                remap_in_place(source.get(name, type=kind), item_ids)
    update = source.get_update(before)
    return update if update != baseline else None


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def _ids_in(data: Any) -> set[str]:
    return {str(i) for i in mentioned_ids(data)}


# --------------------------------------------------------------------------- the run


@dataclass(slots=True)
class Outcome:
    workspace_id: UUID
    # The chosen items → their copies.
    ids: dict[UUID, UUID]


def _document(state: bytes) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    doc.apply_update(state)
    return doc


async def _state_of(services: Services, doc_id: str) -> bytes:
    """A document, as an update: what is read or copied of it is, away from the loop."""
    return (await services.load_doc(doc_id)).get_update()


async def _copy_of(services: Services, doc_id: str) -> Doc[Any]:
    return await asyncio.to_thread(_document, await _state_of(services, doc_id))


@dataclass(slots=True)
class _Seen:
    """What the transfer needs to know of a document."""

    empty: bool
    # Every id written in it, and those of its threads and comments.
    cited: set[str]
    comments: set[str]


def _seen(state: bytes) -> _Seen:
    doc = _document(state)
    encoded = encode_doc(doc)
    comments = {
        key
        for name in ("threads", "comments")
        if name in encoded
        for key in _entries(doc, name)
        if _is_uuid(key)
    }
    return _Seen(not encoded, _ids_in(encoded), comments)


def _copied(
    state: bytes,
    ids: Mapping[str, str],
    rows: set[str] | None = None,
    extract: Callable[[Any], set[UUID]] | None = None,
) -> tuple[bytes, frozenset[UUID]]:
    """A copy of a document (`copy_document`), only `rows` kept of a database, and the
    files `extract` finds in it."""
    copy = copy_document(_document(state), ids)
    if rows is not None:
        keep_rows(copy, rows)
    return copy.get_update(), frozenset(extract(copy) if extract is not None else ())


def _select(
    source_root: Doc[Any], dest_root: Doc[Any], chosen: list[UUID], parent: UUID | None
) -> Selection:
    selection = select_items(read_tree(source_root), chosen)
    check_destination(read_tree(dest_root), parent)
    return selection


def _without_rows(state: bytes, rows: Iterable[str]) -> bytes:
    """What removes the values of some rows from a database."""
    doc = _document(state)
    values = doc.get(PAGES, type=Map)
    before = doc.get_state()
    with doc.transaction(origin="transfer"):
        for row_id in rows:
            if row_id in values:
                del values[row_id]
    return doc.get_update(before)


async def _apply(services: Services, doc_id: str, update: bytes | None, user: object) -> None:
    if update is not None:
        await services.hub.apply_server_update(doc_id, update, user)


async def _own_synced(services: Services, source_ws: UUID, source_root: Doc[Any]) -> set[str]:
    """The synced contents registered in the source tree that belong to its workspace."""
    ids = [UUID(k) for k in _entries(source_root, SYNCED) if _is_uuid(k) and str(UUID(k)) == k]
    owners = await services.documents.claim_pages(ids, source_ws)
    return {str(i) for i in ids if owners.get(i) == source_ws}


@dataclass(slots=True)
class _Held:
    """What the carried items hold, as read at one time."""

    documents: dict[str, bytes]
    comments: dict[str, bytes]
    # Ids of the threads and of the comments.
    comment_ids: set[str]
    synced: dict[str, bytes]
    row_databases: dict[UUID, Doc[Any]]
    files: list[UUID]


async def _gather(
    services: Services, source_ws: UUID, source_root: Doc[Any], selection: Selection, mode: Mode
) -> _Held:
    documents: dict[str, bytes] = {}
    cited: set[str] = set()
    for item_id in [*selection.of_kind("page"), *selection.of_kind(DATABASE)]:
        state = documents[str(item_id)] = await _state_of(services, str(item_id))
        cited |= (await asyncio.to_thread(_seen, state)).cited
    # Synced contents shown in the carried pages, and in those contents, recursively.
    registered = await _own_synced(services, source_ws, source_root)
    synced: dict[str, bytes] = {}
    pending = cited & registered
    while pending:
        sync_id = pending.pop()
        synced[sync_id] = await _state_of(services, sync_id)
        found = (await asyncio.to_thread(_seen, synced[sync_id])).cited
        cited |= found
        pending |= (found & registered) - synced.keys()
    # Comments follow a move; a copy starts without them, as a duplicate does (#44).
    comments: dict[str, bytes] = {}
    # Their ids change too: the comment index knows each by its id alone.
    comment_ids: set[str] = set()
    for item_id in selection.of_kind("page") if mode == "move" else ():
        state = await _state_of(services, COMMENTS_PREFIX + str(item_id))
        look = await asyncio.to_thread(_seen, state)
        if not look.empty:
            comments[str(item_id)] = state
            cited |= look.cited
            comment_ids |= {key.lower() for key in look.comments}
    row_databases: dict[UUID, Doc[Any]] = {}
    for db_id in set(selection.rows_alone.values()):
        row_databases[db_id] = await _copy_of(services, str(db_id))
    # Files of the source workspace cited anywhere in what is carried.
    source_pages = _entries(source_root, PAGES)
    for item_id in selection.ids:
        entry = source_pages.get(str(item_id))
        if entry is not None:
            cited |= _ids_in(encode_value(entry))
    for row_id, db_id in selection.rows_alone.items():
        values = row_databases[db_id].get(PAGES, type=Map).get(str(row_id))
        if isinstance(values, Map):
            cited |= _ids_in(encode_value(values))
    known = await services.files.get_many([UUID(i) for i in cited])
    files = [f.id for f in known.values() if f.workspace_id == source_ws]
    return _Held(documents, comments, comment_ids, synced, row_databases, files)


def _later(
    now: bytes, then: bytes, copy: bytes, ids: Mapping[str, str], rows: set[str] | None
) -> bytes | None:
    """What changed in a document since `then`, for its copy; None if nothing did."""
    doc = _document(now)
    before = _document(then)
    if doc.get_update(before.get_state()) == before.get_update(before.get_state()):
        return None
    target = _document(copy)
    start = target.get_state()
    target.apply_update(doc.get_update(before.get_state()))
    present = set(target.keys())
    with target.transaction():
        for name, kind in ROOT_TYPES.items():
            if name in present:
                remap_in_place(target.get(name, type=kind), ids)
    if rows is not None:
        keep_rows(target, rows)
    return target.get_update(start)


async def _catch_up(
    services: Services,
    user: Any,
    source_id: str,
    copy_id: str,
    then: bytes,
    ids: Mapping[str, str],
    rows: set[str] | None = None,
) -> None:
    now = await _state_of(services, source_id)
    if now == then:
        return
    if source_id.startswith(COMMENTS_PREFIX):
        look = await asyncio.to_thread(_seen, now)
        ids = {key.lower(): str(uuid4()) for key in look.comments} | dict(ids)
    copy = await _state_of(services, copy_id)
    await _apply(
        services, copy_id, await asyncio.to_thread(_later, now, then, copy, ids, rows), user
    )


async def transfer(
    services: Services,
    user: Any,
    source_ws: UUID,
    chosen: list[UUID],
    dest_ws: UUID,
    parent: UUID | None,
    mode: Mode,
) -> Outcome:
    """Moves or copies items of `source_ws` under `parent` (None: the root) of `dest_ws`.
    Rights are checked by the caller. Raises `TransferError`."""
    if source_ws == dest_ws:
        raise TransferError("The page is already in this workspace.", "same_workspace")
    user_id: UUID = user.user.id
    source_root_id, dest_root_id = root_doc_id(source_ws), root_doc_id(dest_ws)
    source_root = await _copy_of(services, source_root_id)
    dest_root = await _copy_of(services, dest_root_id)
    selection = await asyncio.to_thread(_select, source_root, dest_root, chosen, parent)
    # The tree is the workspace's own document: an entry may be keyed by the id of another
    # workspace's page, whose documents must never be read nor written here (#453).
    carried = [*selection.ids, *set(selection.rows_alone.values())]
    owners = await services.documents.claim_pages(carried, source_ws)
    if any(owners.get(i) != source_ws for i in carried):
        raise TransferError("The page does not exist.", "page_not_found")

    pages = selection.of_kind("page")
    databases = selection.of_kind(DATABASE)
    item_ids = {str(i): str(uuid4()) for i in selection.ids}
    ids = dict(item_ids)
    copied: set[UUID] = set()
    while True:
        # Read again once the files are copied, which may take minutes: what was written
        # meanwhile goes along.
        held = await _gather(services, source_ws, source_root, selection, mode)
        files = [f for f in held.files if f not in copied]
        for new in [*held.synced, *map(str, files), *held.comment_ids]:
            ids.setdefault(new, str(uuid4()))
        if not files:
            break
        for file_id in files:
            await services.files.copy(file_id, dest_ws, UUID(ids[str(file_id)]), user_id)
        copied.update(files)
        source_root = await _copy_of(services, source_root_id)
    documents, synced, row_databases = held.documents, held.synced, held.row_databases
    dest_root = await _copy_of(services, dest_root_id)

    def rows_of(doc_id: str) -> set[str] | None:
        if UUID(doc_id) not in databases:
            return None
        return {ids[str(n.id)] for n in selection.items if n.parent_id == UUID(doc_id)}

    written: dict[UUID, frozenset[UUID]] = {}
    for doc_id, state in [*documents.items(), *synced.items()]:
        copy, cited = await asyncio.to_thread(
            _copied, state, ids, rows_of(doc_id), services.references.extract
        )
        await services.hub.apply_server_update(ids[doc_id], copy, user)
        written[UUID(ids[doc_id])] = cited
    for page_id, state in held.comments.items():
        copy, _ = await asyncio.to_thread(_copied, state, ids)
        await services.hub.apply_server_update(COMMENTS_PREFIX + ids[page_id], copy, user)

    row_values = {}
    for row_id, db_id in selection.rows_alone.items():
        db = row_databases[db_id]
        values = db.get(PAGES, type=Map).get(str(row_id))
        row_values[row_id] = (_entries(db, PROPERTIES), values if isinstance(values, Map) else None)
    update = await asyncio.to_thread(
        write_entries,
        source_root,
        dest_root,
        selection,
        ids,
        parent,
        user_id,
        mode,
        synced=list(synced),
        row_values=row_values,
    )
    await _apply(services, dest_root_id, update, user)
    await services.projector.flush()
    for written_id, cited in written.items():
        services.references.notify(written_id, cited, user_id)

    if mode == "move":
        # What was written in the pages while they were copied.
        for doc_id, state in [*documents.items(), *synced.items()]:
            await _catch_up(services, user, doc_id, ids[doc_id], state, ids, rows_of(doc_id))
        for page in map(str, pages):
            await _catch_up(
                services,
                user,
                COMMENTS_PREFIX + page,
                COMMENTS_PREFIX + ids[page],
                held.comments.get(page, _NOTHING),
                ids,
            )
        await _clear(services, user, source_ws, source_root, selection, item_ids)
    return Outcome(dest_ws, {top: UUID(item_ids[str(top)]) for top in selection.tops})


async def _clear(
    services: Services,
    user: Any,
    source_ws: UUID,
    source_root: Doc[Any],
    selection: Selection,
    item_ids: dict[str, str],
) -> None:
    """The source side of a move: rows' values, the tree, then links left behind."""
    for db_id in set(selection.rows_alone.values()):
        rows = [str(row_id) for row_id, of in selection.rows_alone.items() if of == db_id]
        state = await _state_of(services, str(db_id))
        await _apply(
            services, str(db_id), await asyncio.to_thread(_without_rows, state, rows), user
        )
    cleared = await asyncio.to_thread(clear_source, source_root, selection, item_ids)
    await _apply(services, root_doc_id(source_ws), cleared, user)
    await services.projector.flush()
    # Pages left behind that link to the moved ones: found by their stored updates.
    carried = set(item_ids)
    staying = [
        str(p.id)
        for p in await services.documents.list_pages(source_ws)
        if str(p.id) not in carried and p.kind in ("page", DATABASE)
    ]
    staying += [s for s in await _own_synced(services, source_ws, source_root) if s not in carried]
    for doc_id in sorted(await services.store.mentioning(staying, list(item_ids))):
        stored = (await services.load_doc(doc_id)).get_update()
        update = await asyncio.to_thread(remapped_update, stored, item_ids)
        if update is not None:
            await _apply(services, doc_id, update, user)
