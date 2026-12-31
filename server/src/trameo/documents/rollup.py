"""Rollup columns (#417, ADR 0055), mirror of `packages/workspace/src/rollup.ts`.

A rollup reads a column of the rows linked by a relation (or a reverse relation) of its
database, and computes a function over their values. It stores no value:

    properties[<id>] = {name, type: "rollup", order, createdAt,
                        rollupRelation, rollupColumn, rollupFunction}

`rollup_type` and `run_rollup` are pure, run against `rollup-cases.json` on both sides.
`rollup_columns` gives the types, errors and values of the rollups of a database from the
documents of the databases they read (`rollup_targets`); `documents.linked` loads them.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map

from trameo.core.pause import Pause
from trameo.core.rollup_types import (  # noqa: F401  (re-exported)
    ROLLUP_FUNCTIONS,
    RollupError,
    RollupErrorCode,
    RollupType,
    rollup_type,
)
from trameo.documents import formula
from trameo.documents.properties import (
    PAST_LIMIT,
    PROP_PREFIX,
    REVERSE_RELATION,
    ROLLUP,
    LinkedColumns,
    PropertyDef,
    RollupState,
    ValueReader,
    clean_property_name,
    column_value_type,
    first_by_name,
    former_member,
    formula_types,
    normalize_value,
    read_properties,
    root_entry,
)
from trameo.documents.rows import database_rows
from trameo.documents.tree import PAGES

# Characters of a list, and of all those of a database: a few linked pages with long titles
# would otherwise be written again in every row.
MAX_LIST = 10_000
MAX_LISTED = 50_000_000


def _is_empty(value: Any, value_type: str) -> bool:
    if value_type == "checkbox":
        return value is not True
    return value is None or value == "" or (isinstance(value, list) and not value)


def _items(value: Any) -> list[Any]:
    """Items of a value: one per element of a list (multi-select, people, relations, files)."""
    return list(value) if isinstance(value, list) else [value]


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _item_key(item: Any) -> str:
    """Identity of an item for `countUnique`, as JavaScript tells them apart."""
    if isinstance(item, dict):
        start = item.get("start")
        if isinstance(start, str):
            return f"d:{start}/{item.get('end') or ''}"
        return f"f:{item.get('fileId') or item.get('url') or item.get('name') or ''}"
    if isinstance(item, bool):
        return f"boolean:{'true' if item else 'false'}"
    if _is_number(item):
        return f"number:{formula.number_text(float(item))}"
    return f"string:{item}"


def _units(text: str) -> int:
    """Length of a text as JavaScript counts it."""
    return len(text) + sum(1 for c in text if c > "\uffff") if not text.isascii() else len(text)


def _number(value: float) -> int | float:
    """A result as JavaScript holds it: an integral float written as an integer."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        return int(value)
    return value


def _dates(values: Sequence[Any]) -> list[dict[str, str]]:
    return [v for v in values if isinstance(v, dict) and isinstance(v.get("start"), str)]


def run_rollup(
    fn: str,
    value_type: str,
    values: Sequence[Any],
    text: Callable[[Any], Sequence[str]],
) -> Any:
    """Result of `fn` over the values of the linked rows (one per row, None when empty),
    for a column compared as `value_type`; `text` gives the readable items of a value (for
    `list`). None when there is nothing to compute; call `rollup_type` first."""
    filled = [v for v in values if v is not None and not _is_empty(v, value_type)]
    if fn == "count":
        return len(values)
    if fn == "countFilled":
        return len(filled)
    if fn == "countEmpty":
        return len(values) - len(filled)
    if fn == "countUnique":
        return len({_item_key(item) for value in filled for item in _items(value)})
    if fn in ("percentChecked", "percentUnchecked"):
        if not values:
            return None
        share = len(filled) / len(values)
        return _number(share if fn == "percentChecked" else 1 - share)
    if fn in ("sum", "average"):
        numbers = [v for v in filled if _is_number(v)]
        if not numbers:
            return None
        total: float = 0
        for n in numbers:
            total += n
        return _number(total if fn == "sum" else total / len(numbers))
    if fn in ("min", "max"):
        if value_type == "number":
            numbers = [v for v in filled if _is_number(v)]
            if not numbers:
                return None
            return _number(min(numbers) if fn == "min" else max(numbers))
        starts = sorted(d["start"] for d in _dates(filled))
        if not starts:
            return None
        return {"start": starts[0] if fn == "min" else starts[-1]}
    if fn == "range":
        ranges = _dates(filled)
        if not ranges:
            return None
        start = sorted(d["start"] for d in ranges)[0]
        end = sorted(d.get("end") or d["start"] for d in ranges)[-1]
        return {"start": start} if end == start else {"start": start, "end": end}
    if fn == "list":
        out: list[str] = []
        left = MAX_LIST
        for item in (t for value in filled for t in text(value) if t != ""):
            if _units(item) > left:
                # The start of the item, never half of a character.
                cut = item.encode("utf-16-le")[: 2 * left].decode("utf-16-le", "ignore")
                out.append(cut + "…")
                break
            left = max(left - _units(item) - 2, 0)
            out.append(item)
        return ", ".join(out) if out else None
    return None


def rollup_text(
    prop: PropertyDef,
    value_type: str,
    value: Any,
    names: Callable[[str], str],
    titles: Callable[[str], str],
) -> list[str]:
    """Readable items of a value of `prop` (compared as `value_type`), for `list`: option
    names, people's names (`names`), pages' titles (`titles`), file names, the start of a
    date, numbers as JavaScript writes them."""
    if value_type == "select":
        return [prop.option_name(value) or ""]
    if value_type == "multiSelect":
        return [prop.option_name(v) or "" for v in value]
    if value_type == "person":
        return [names(v) for v in value]
    if value_type == "relation":
        return [titles(v) for v in value]
    if value_type == "files":
        return [item["name"] for item in value]
    if value_type == "date":
        return [value["start"]]
    if value_type == "number":
        return [formula.number_text(float(value))]
    return [value] if isinstance(value, str) else []


# --- Columns --------------------------------------------------------------------------


def linked_database(relation: PropertyDef | None, reverse_names: Mapping[str, str]) -> str | None:
    """The database whose rows a relation (limited to a database) or a valid reverse
    relation (`reverse_names`: the valid ones, see `LinkedColumns.names`) links to."""
    if relation is None:
        return None
    if relation.type == "relation":
        return relation.relation_to or None
    if relation.type == REVERSE_RELATION and relation.id in reverse_names:
        return relation.source
    return None


def rollup_targets(db: Doc[Any], reverse_names: Mapping[str, str]) -> list[UUID]:
    """The databases whose documents the rollups of `db` read, each once, in column order."""
    props = read_properties(db)
    by_id = {p.id: p for p in props}
    out: list[UUID] = []
    for prop in props:
        if prop.type != ROLLUP or prop.rollup_relation is None:
            continue
        target = linked_database(by_id.get(prop.rollup_relation), reverse_names)
        if target is not None and UUID(target) not in out:
            out.append(UUID(target))
    return out


def reads_rollup(column: PropertyDef, by_name: Mapping[str, PropertyDef]) -> bool:
    """Whether a column reads a rollup: is one, or is a formula that reads one, directly
    or through other formulas (`by_name`: the columns of its database by lowercase name)."""
    seen = {column.id}
    waiting = [column]
    while waiting:
        current = waiting.pop()
        if current.type == ROLLUP:
            return True
        if current.type != "formula":
            continue
        try:
            names = formula.formula_properties(formula.parse_formula(current.formula))
        except formula.FormulaError:
            continue
        for name in names:
            target = by_name.get(clean_property_name(name).lower())
            if target is not None and target.id not in seen:
                seen.add(target.id)
                waiting.append(target)
    return False


@dataclass(frozen=True, slots=True)
class _Linked:
    """A database read by rollups: its columns, by lowercase name, the types of its
    formulas, and every value of its rows (trash excluded) by row id."""

    columns: list[PropertyDef]
    by_name: dict[str, PropertyDef]
    formulas: dict[str, formula.FormulaType]
    values: dict[str, dict[str, Any]]
    # The formulas past a limit, by row id.
    past_limit: dict[str, frozenset[str]]


async def rollup_columns(
    root: Doc[Any],
    database_id: UUID,
    db: Doc[Any],
    reverse: LinkedColumns,
    docs: Mapping[UUID, Doc[Any]],
    people: Mapping[str, str] | None = None,
    titles: Mapping[str, str] | None = None,
) -> LinkedColumns:
    """`reverse` (the reverse relations of the database `database_id`, document `db`, see
    `documents.reverse`) with the types, errors and values of its rollups (`rollupView`
    in TS). `docs`: documents of the databases the rollups read (`rollup_targets`); a
    rollup whose database is missing there is not shown. The values of the linked rows
    include their formulas, which read people's names in `people` and pages' titles in
    `titles` (also the items `list` writes)."""
    names = people or {}
    page_titles = titles or {}
    props = read_properties(db)
    by_id = {p.id: p for p in props}
    rows = database_rows(root, database_id)
    states: dict[str, RollupState] = {}
    values: dict[str, dict[str, Any]] = {r: dict(v) for r, v in reverse.values.items()}
    linked_cache: dict[UUID, _Linked] = {}
    # Linked rows of each row by relation, read once however many rollups read it.
    ids_of: dict[str, dict[str, list[str]]] = {}
    listed = 0
    pause = Pause()

    async def linked_rows(target: UUID) -> _Linked:
        """Columns and values of the rows of a linked database, computed once."""
        if target not in linked_cache:
            doc = docs[target]
            columns = read_properties(doc)
            entries = doc.get(PAGES, type=Map)
            found: dict[str, dict[str, Any]] = {}
            past_limit: dict[str, frozenset[str]] = {}
            reader = ValueReader(columns)
            for row in database_rows(root, target):
                await pause()
                entry = entries.get(str(row.id))
                found[str(row.id)] = reader.values(
                    entry if isinstance(entry, Map) else None,
                    root_entry(root, row.id),
                    names,
                    page_titles,
                )
                if reader.past_limit:
                    past_limit[str(row.id)] = reader.past_limit
            linked_cache[target] = _Linked(
                columns, first_by_name(columns), formula_types(columns), found, past_limit
            )
        return linked_cache[target]

    for prop in props:
        if prop.type != ROLLUP:
            continue
        if prop.rollup_relation is None or prop.rollup_column is None:
            states[prop.id] = RollupState(error="function")
            continue
        fn = str(prop.rollup_function)
        relation = by_id.get(prop.rollup_relation)
        target_id = linked_database(relation, reverse.names)
        if relation is None or target_id is None:
            states[prop.id] = RollupState(error="relation")
            continue
        target = UUID(target_id)
        if target not in docs:
            continue
        target_rows = await linked_rows(target)
        read = next((c for c in target_rows.columns if c.id == prop.rollup_column), None)
        if read is None:
            states[prop.id] = RollupState(error="column")
            continue
        if reads_rollup(read, target_rows.by_name):
            states[prop.id] = RollupState(error="cycle")
            continue
        kind = column_value_type(read, target_rows.formulas)
        result_type = rollup_type(fn, kind)
        if isinstance(result_type, RollupError):
            states[prop.id] = RollupState(error=result_type.code)
            continue
        states[prop.id] = RollupState(type=result_type)

        def text(value: Any, read: PropertyDef = read, kind: str = kind) -> list[str]:
            return rollup_text(
                read,
                kind,
                value,
                lambda account: names.get(account) or former_member(),
                lambda page: page_titles.get(page, ""),
            )

        linked = target_rows.values
        if relation.id not in ids_of:
            ids_of[relation.id] = {}
            for row in rows:
                await pause()
                row_id = str(row.id)
                if relation.type == REVERSE_RELATION:
                    ids = reverse.values.get(row_id, {}).get(relation.id) or []
                else:
                    entry = db.get(PAGES, type=Map).get(row_id)
                    raw = entry.get(PROP_PREFIX + relation.id) if isinstance(entry, Map) else None
                    ids = normalize_value(relation, raw) or []
                ids_of[relation.id][row_id] = [i for i in ids if i in linked]
        for row_id, ids in ids_of[relation.id].items():
            await pause()
            # A result without it would be wrong. A count of the linked rows reads none.
            if fn != "count" and any(read.id in target_rows.past_limit.get(i, ()) for i in ids):
                values.setdefault(row_id, {})[prop.id] = PAST_LIMIT
                continue
            result = (
                run_rollup(fn, kind, [linked[i].get(read.id) for i in ids], text)
                if listed <= MAX_LISTED
                else None
            )
            if fn == "list" and isinstance(result, str):
                listed += len(result)
            if result is not None:
                values.setdefault(row_id, {})[prop.id] = result
    return LinkedColumns(reverse.names, values, states)
