"""Reverse relation columns (#416, ADR 0054), mirror of `packages/workspace/src/reverse.ts`.

A relation of database A limited to the rows of database B can be shown in B: a column of
type `reverseRelation` in B's document, `{source: A, sourceProperty: <relation>}`, that
stores no value. Its value for a row of B lists the rows of A (tree order, trash excluded)
whose relation links to it. The column is valid only while A is a database of the tree,
out of the trash, whose `sourceProperty` is still a relation limited to B; an invalid
column is shown nowhere.

`reverse_columns` is pure: the caller loads the source documents (`reverse_sources` says
which), or lets `load_reverse` do it with its own loader; `documents.linked.load_linked`
gives them with the rollups (#417), which can read a reverse relation.
"""

from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map

from trameo.documents.properties import (
    MAX_MULTI,
    PROP_PREFIX,
    REVERSE_RELATION,
    LinkedColumns,
    PropertyDef,
    clean_property_name,
    normalize_value,
    read_properties,
)
from trameo.documents.rows import database_rows
from trameo.documents.tree import PAGES, PageNode, effective_parents, read_tree

LoadDoc = Callable[[str], Awaitable[Doc[Any]]]


def live_databases(root: Doc[Any]) -> dict[UUID, PageNode]:
    """Databases of the tree outside the trash (neither them nor an ancestor trashed)."""
    nodes = read_tree(root)
    parents = effective_parents(nodes)
    by_id = {n.id: n for n in nodes}
    trashed: dict[UUID, bool] = {}

    def in_trash(node_id: UUID) -> bool:
        path: list[UUID] = []
        current: UUID | None = node_id
        found = False
        while current is not None:
            if current in trashed:
                found = trashed[current]
                break
            path.append(current)
            if by_id[current].trashed_at_ms is not None:
                found = True
                break
            current = parents.get(current)
        for visited in path:
            trashed[visited] = found
        return found

    return {n.id: n for n in nodes if n.kind == "database" and not in_trash(n.id)}


def _reverse_props(db: Doc[Any]) -> list[PropertyDef]:
    return [
        p
        for p in read_properties(db)
        if p.type == REVERSE_RELATION and p.source is not None and p.source_property is not None
    ]


def reverse_sources(root: Doc[Any], db: Doc[Any]) -> list[UUID]:
    """Source databases whose documents the reverse columns of `db` need: only databases
    of the tree of `root` outside the trash, each once, in column order."""
    live = live_databases(root)
    out: list[UUID] = []
    for prop in _reverse_props(db):
        source = UUID(str(prop.source))
        if source in live and source not in out:
            out.append(source)
    return out


def reverse_columns(
    root: Doc[Any],
    database_id: UUID,
    db: Doc[Any],
    sources: Mapping[UUID, Doc[Any]],
) -> LinkedColumns:
    """The valid reverse columns of the database `database_id` (document `db`), their
    names and values. `sources`: documents of the source databases (`reverse_sources`); a
    column whose source is missing there is not valid."""
    live = live_databases(root)
    valid: list[tuple[PropertyDef, UUID, PropertyDef]] = []
    columns: dict[UUID, dict[str, PropertyDef]] = {}
    for prop in _reverse_props(db):
        source = UUID(str(prop.source))
        doc = sources.get(source)
        if source not in live or doc is None:
            continue
        if source not in columns:
            columns[source] = {p.id: p for p in read_properties(doc)}
        relation = columns[source].get(str(prop.source_property))
        if relation is None or relation.type != "relation":
            continue
        if relation.relation_to != str(database_id):
            continue
        valid.append((prop, source, relation))

    names: dict[str, str] = {}
    for prop, source, relation in valid:
        title = clean_property_name(live[source].title)
        siblings = sum(1 for _, other, _ in valid if other == source)
        if not title:
            names[prop.id] = prop.name
        elif siblings > 1 and relation.name:
            names[prop.id] = f"{title} ({relation.name})"
        else:
            names[prop.id] = title

    targets = {str(row.id) for row in database_rows(root, database_id)}
    values: dict[str, dict[str, list[str]]] = {}
    rows_of: dict[UUID, list[PageNode]] = {}
    for prop, source, relation in valid:
        if source not in rows_of:
            rows_of[source] = database_rows(root, source)
        entries = sources[source].get(PAGES, type=Map)
        for row in rows_of[source]:
            entry = entries.get(str(row.id))
            if not isinstance(entry, Map):
                continue
            linked = normalize_value(relation, entry.get(PROP_PREFIX + relation.id)) or []
            for target in linked:
                if target not in targets:
                    continue
                found = values.setdefault(target, {}).setdefault(prop.id, [])
                if len(found) < MAX_MULTI and str(row.id) not in found:
                    found.append(str(row.id))
    return LinkedColumns(names, values)


async def load_reverse(
    root: Doc[Any], database_id: UUID, db: Doc[Any], load: LoadDoc
) -> LinkedColumns:
    """`reverse_columns`, the source documents read with `load` (document id → document).
    A database showing one of its own relations reuses `db`."""
    sources: dict[UUID, Doc[Any]] = {}
    for source in reverse_sources(root, db):
        sources[source] = db if source == database_id else await load(str(source))
    return reverse_columns(root, database_id, db, sources)
