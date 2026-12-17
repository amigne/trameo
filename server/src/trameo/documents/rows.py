"""Rows of a database for the API (#17, ADR 0023): read, add, change, trash.

A database is an item of the tree whose rows are its child pages (ADR 0007): titles,
icons and stamps (ADR 0022) are in the root document, values in the database document
(`database.ts`). These functions change copies of both documents and return the Yjs
updates to apply through the sync hub, like the client would.
"""

import math
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from pycrdt import Doc, Map, Text

from trameo.core.errors import UserError
from trameo.documents.properties import (
    COMPUTED_TYPES,
    MAX_MULTI,
    MAX_TEXT_VALUE,
    PROP_PREFIX,
    REVERSE_RELATION,
    PropertyDef,
    PropertyWriter,
    ReverseColumns,
    file_item,
    normalize_value,
    page_values,
    read_properties,
    root_entry,
)
from trameo.documents.tree import (
    PAGES,
    NewItem,
    PageNode,
    add_items,
    effective_parents,
    read_tree,
)

MAX_TITLE = 500


class RowError(UserError, ValueError):
    """A value or a row the API refuses, with a message for the caller."""

    code = "row_invalid"


@dataclass(frozen=True, slots=True)
class Row:
    id: UUID
    title: str
    icon: str | None
    created_at_ms: float | None
    created_by: str | None
    edited_at_ms: float | None
    edited_by: str | None
    # Column id → stored value (option ids, account ids; computed values included).
    values: dict[str, Any]


def database_rows(root: Doc[Any], database_id: UUID) -> list[PageNode]:
    """Rows of a database in their order, trash and row templates excluded (same as the
    client)."""
    nodes = read_tree(root)
    parents = effective_parents(nodes)
    trashed = {n.id for n in nodes if n.trashed_at_ms is not None}
    return sorted(
        (
            n
            for n in nodes
            if parents.get(n.id) == database_id
            and n.kind == "page"
            and not n.template
            and n.id not in trashed
        ),
        key=lambda n: (n.order, str(n.id)),
    )


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _account(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _page_id(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def read_row(
    root: Doc[Any], db: Doc[Any], node: PageNode, reverse: ReverseColumns | None = None
) -> Row:
    """A row and its values; `reverse`: the reverse relation columns of the database
    (`documents.reverse`), left out when not given."""
    entry = root_entry(root, node.id)
    get = entry.get if entry is not None else (lambda _key: None)
    return Row(
        id=node.id,
        title=node.title,
        icon=node.icon,
        created_at_ms=_number(get("createdAt")),
        created_by=_account(get("createdBy")),
        edited_at_ms=_number(get("editedAt")),
        edited_by=_account(get("editedBy")),
        values={prop.id: value for prop, value in page_values(db, node.id, entry, reverse=reverse)},
    )


def find_column(columns: list[PropertyDef], key: str) -> PropertyDef:
    """A column by id, else by name (case ignored)."""
    for column in columns:
        if column.id == key:
            return column
    folded = key.strip().casefold()
    for column in columns:
        if column.name.casefold() == folded:
            return column
    raise RowError(f"Unknown column: {key}", code="unknown_column", column=key)


def _option(writer: PropertyWriter, column: PropertyDef, raw: object) -> str:
    """An option by id or by name; a new name adds the option, like Notion's API."""
    if not isinstance(raw, str) or not raw.strip():
        raise RowError(f"{column.name}: an option name is expected", column=column.name)
    if any(o.id == raw for o in column.options):
        return raw
    option_id = writer.option(column.id, raw, None)
    if option_id is None:
        raise RowError(f"{column.name}: too many options", column=column.name)
    return option_id


def stored_value(
    writer: PropertyWriter, column: PropertyDef, raw: object, members: Collection[str]
) -> Any:
    """The value to store for an API value, or None to empty the cell. Raises `RowError`."""
    if raw is None:
        return None
    kind = column.type
    name = column.name
    if kind in COMPUTED_TYPES:
        raise RowError(f"{name} is computed: it cannot be written", column=name)
    if kind in ("text", "url", "email"):
        if not isinstance(raw, str):
            raise RowError(f"{name}: a text is expected", column=name)
        return raw[:MAX_TEXT_VALUE] if raw.strip() else None
    if kind == "number":
        if isinstance(raw, bool) or not isinstance(raw, int | float) or not math.isfinite(raw):
            raise RowError(f"{name}: a number is expected", column=name)
        return raw
    if kind == "checkbox":
        if not isinstance(raw, bool):
            raise RowError(f"{name}: true or false is expected", column=name)
        return raw
    if kind == "date":
        value = {"start": raw} if isinstance(raw, str) else raw
        normalized = normalize_value(column, value)
        if normalized is None:
            raise RowError(
                f"{name}: a date YYYY-MM-DD, YYYY-MM-DDTHH:MMZ or {{start, end}} is expected",
                column=name,
            )
        return normalized
    if kind == "select":
        return _option(writer, column, raw)
    if kind == "multiSelect":
        if not isinstance(raw, list):
            raise RowError(f"{name}: a list of options is expected", column=name)
        ids = list(dict.fromkeys(_option(writer, column, v) for v in raw))
        return ids[:MAX_MULTI] or None
    if kind == "person":
        if not isinstance(raw, list) or not all(isinstance(v, str) for v in raw):
            raise RowError(f"{name}: a list of member ids is expected", column=name)
        ids = list(dict.fromkeys(raw))
        unknown = [v for v in ids if v not in members]
        if unknown:
            raise RowError(
                f"{name}: not members of the workspace: {', '.join(unknown)}", column=name
            )
        if column.single and len(ids) > 1:
            raise RowError(f"{name}: a single person", column=name)
        return ids[:MAX_MULTI] or None
    if kind == "relation":
        # Page ids of the workspace (#318): a page deleted since is not checked here.
        if not isinstance(raw, list) or not all(isinstance(v, str) and _page_id(v) for v in raw):
            raise RowError(f"{name}: a list of page ids is expected", column=name)
        ids = list(dict.fromkeys(raw))
        if column.single and len(ids) > 1:
            raise RowError(f"{name}: a single page", column=name)
        return ids[:MAX_MULTI] or None
    if kind == "files":
        if not isinstance(raw, list):
            raise RowError(f"{name}: a list of links {{url, name}} is expected", column=name)
        items = []
        for value in raw:
            # Files of the workspace are sent by their device (ADR 0008): links only here.
            item = file_item(value) if isinstance(value, dict) and "fileId" not in value else None
            if item is None:
                raise RowError(f"{name}: only links {{url, name}} can be written here", column=name)
            items.append(item)
        return items[:MAX_MULTI] or None
    raise RowError(f"{name}: unsupported type ({kind})", column=name)


def _write_values(
    db: Doc[Any],
    row_id: UUID,
    values: Mapping[str, object],
    members: Collection[str],
    *,
    new: bool,
) -> None:
    # A reverse relation, never written, is found by name only after the other columns.
    columns = sorted(read_properties(db), key=lambda c: c.type == REVERSE_RELATION)
    rows = db.get(PAGES, type=Map)
    writer = PropertyWriter(db)
    resolved = [(find_column(columns, key), raw) for key, raw in values.items()]
    stored = [(column, stored_value(writer, column, raw, members)) for column, raw in resolved]
    if new:
        missing = [
            c.name
            for c in columns
            if c.required and next((v for col, v in stored if col.id == c.id), None) is None
        ]
        if missing:
            raise RowError(f"Missing required value: {', '.join(missing)}", code="required_missing")
    else:
        emptied = [c.name for c, v in stored if c.required and v is None]
        if emptied:
            raise RowError(f"Required value: {', '.join(emptied)}", code="required_value")
    entry = rows.get(str(row_id))
    if not isinstance(entry, Map):
        entry = Map()
        rows[str(row_id)] = entry
    for column, value in stored:
        key = PROP_PREFIX + column.id
        if value is None:
            if key in entry:
                del entry[key]
        else:
            entry[key] = value


def _changes(doc: Doc[Any], before: bytes, change: Any) -> bytes | None:
    """Runs `change` in a transaction of `doc`; the update it made, or None. A deletion
    leaves the state vector as it was: the updates are compared, not the states."""
    baseline = doc.get_update(before)
    with doc.transaction(origin="api"):
        change()
    update = doc.get_update(before)
    return update if update != baseline else None


@dataclass(frozen=True, slots=True)
class RowUpdates:
    row_id: UUID
    root: bytes | None
    db: bytes | None


def add_row(
    root: Doc[Any],
    db: Doc[Any],
    database_id: UUID,
    title: str,
    values: Mapping[str, object],
    user: UUID,
    members: Collection[str],
) -> RowUpdates:
    """A new row at the end of the database. Values are checked before anything changes."""
    row_id = uuid4()
    db_update = _changes(
        db, db.get_state(), lambda: _write_values(db, row_id, values, members, new=True)
    )
    root_update = add_items(
        root,
        [NewItem(row_id, "page", title.strip()[:MAX_TITLE])],
        database_id,
        created_by=user,
    )
    return RowUpdates(row_id, root_update, db_update)


def update_row(
    root: Doc[Any],
    db: Doc[Any],
    row_id: UUID,
    title: str | None,
    values: Mapping[str, object] | None,
    user: UUID,
    members: Collection[str],
) -> RowUpdates:
    """Changes the title and the given values (null empties a cell); stamps the row."""
    entry = root_entry(root, row_id)
    if entry is None:
        raise RowError("Row not found", code="row_not_found")
    db_update = None
    if values:
        db_update = _changes(
            db, db.get_state(), lambda: _write_values(db, row_id, values, members, new=False)
        )

    def change_root() -> None:
        if title is not None:
            text = entry.get("title")
            cleaned = title.strip()[:MAX_TITLE]
            if isinstance(text, Text):
                if str(text) != cleaned:
                    del text[:]
                    text += cleaned
            else:
                entry["title"] = Text(cleaned)
        if title is not None or db_update is not None:
            entry["editedAt"] = float(time.time() * 1000)
            entry["editedBy"] = str(user)

    root_update = _changes(root, root.get_state(), change_root)
    return RowUpdates(row_id, root_update, db_update)


def trash_row(root: Doc[Any], row_id: UUID) -> bytes | None:
    """Puts a row in the trash (restored from the trash like any page)."""
    entry = root_entry(root, row_id)
    if entry is None:
        raise RowError("Row not found", code="row_not_found")

    def change() -> None:
        entry["trashedAt"] = float(time.time() * 1000)

    return _changes(root, root.get_state(), change)
