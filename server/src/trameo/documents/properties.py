"""Page properties (ADR 0014): definitions in the workspace root document, one value per
page. Mirror of `packages/workspace/src/properties.ts`; both sides must agree.

    properties: Map<property_id, Map>
      name       str    display name
      type       str    `PROPERTY_TYPES`; unknown types are kept, their values ignored
      display    str    `always`, `filled` (default, not written) or `hidden`
      order      str    fractional order key
      createdAt  float  ms
      options    Map<option_id, Map{name, color, order}>   select / multiSelect choices
      source     str    reverseRelation only: the database whose relation it shows
      sourceProperty str  reverseRelation only: that relation column (ADR 0054)
      rollupRelation str  rollup only: the relation (or reverse relation) it reads
      rollupColumn   str  rollup only: the column of the linked database it reads
      rollupFunction str  rollup only: `ROLLUP_FUNCTIONS` (ADR 0055)
    pages[id]["prop:<property_id>"] = value

The server only reads values (export, future projection) and writes them on import.
"""

import math
import re
import time
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map, Text

from trameo.core.attributes import is_day
from trameo.core.i18n import tr
from trameo.core.numbers import storable
from trameo.core.planned import (  # noqa: F401  (re-exported)
    PlannedColumn,
    PlannedFilter,
    PlannedValue,
    PlannedView,
    date_value,
)
from trameo.core.rollup_types import ROLLUP_FUNCTIONS, value_type
from trameo.documents import formula

PROPERTIES = "properties"
# Number display (#17), mirror of `NUMBER_FORMATS` in `properties.ts`; "plain" not written.
NUMBER_FORMATS = (
    "plain",
    "thousands",
    "percent",
    "EUR",
    "CHF",
    "USD",
    "GBP",
    "JPY",
    "CAD",
    "AUD",
    "CNY",
    "INR",
    "KRW",
    "BRL",
    "RUB",
    "TRY",
    "MXN",
    "SEK",
    "NOK",
    "DKK",
    "PLN",
)
PROP_PREFIX = "prop:"
# Page entry key: the order of its properties, ids (#396, mirror of `property-order.ts`).
PROPERTY_ORDER = "propOrder"
PROPERTY_TYPES = (
    "text",
    "number",
    "checkbox",
    "date",
    "select",
    "multiSelect",
    "url",
    "email",
    "person",
    "relation",
    "files",
    "createdTime",
    "editedTime",
    "createdBy",
    "editedBy",
    "formula",
    "reverseRelation",
    "rollup",
)
# A column of a database listing the rows of another database whose relation links to
# each row (#416, ADR 0054): computed from that database's document (`documents.reverse`).
REVERSE_RELATION = "reverseRelation"
# A value computed over the rows of another database linked by a relation (or a reverse
# relation) of the row (#417, ADR 0055): see `documents.rollup`.
ROLLUP = "rollup"
# Values never written: read from the page entry (ADR 0022, `computedValue` in TS),
# computed from the other values of the page (`formula`, #94, ADR 0040), or from another
# database (`reverseRelation`, `rollup`).
COMPUTED_TYPES = (
    "createdTime",
    "editedTime",
    "createdBy",
    "editedBy",
    "formula",
    REVERSE_RELATION,
    ROLLUP,
)
# Columns computed from the documents of other databases (`LinkedColumns`).
LINKED_TYPES = (REVERSE_RELATION, ROLLUP)
# Types whose values are page ids, shown by the pages' titles.
PAGE_TYPES = ("relation", REVERSE_RELATION)
SELECT_TYPES = ("select", "multiSelect")


def type_label(kind: str) -> str:
    """The name of a property type, in the current language (same as the web app)."""
    labels = {
        "text": tr("text"),
        "number": tr("number"),
        "checkbox": tr("checkbox"),
        "date": tr("date"),
        "select": tr("select"),
        "multiSelect": tr("multi-select"),
        "url": tr("link"),
        "email": tr("email"),
        "person": tr("person"),
        "relation": tr("relation"),
        "files": tr("files"),
        "createdTime": tr("created time"),
        "editedTime": tr("edited time"),
        "createdBy": tr("created by"),
        "editedBy": tr("edited by"),
        "formula": tr("formula"),
        "reverseRelation": tr("reverse relation"),
        "rollup": tr("rollup"),
    }
    return labels.get(kind, kind)


def former_member() -> str:
    """Name shown for an account that is no longer a member of the workspace (#23)."""
    return tr("Former member")


TAG_COLORS = ("gray", "red", "orange", "yellow", "green", "blue", "purple", "pink")
MAX_PROPERTIES = 200
# Formulas of a cycle followed before giving up.
MAX_CYCLE = 32
# Definitions read in a document: more than `MAX_PROPERTIES`, which people adding some at
# the same time can go past.
MAX_READ_PROPERTIES = 2 * MAX_PROPERTIES
MAX_PROPERTY_NAME = 80
MAX_OPTIONS = 200
# Options read in a document, as for the definitions above.
MAX_READ_OPTIONS = 2 * MAX_OPTIONS
MAX_TEXT_VALUE = 2000
MAX_MULTI = 50
# Characters read of the title of a page (`documents.tree`).
MAX_TITLE = 1000
# The last moment a date can name (the end of the year 9999), in milliseconds.
MAX_TIME_MS = 253_402_300_799_999

_DATE_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}Z)?")
MAX_FILE_NAME = 255
_MEDIA_TYPE = re.compile(r"[A-Za-z]+/[\w.+-]+")
_LINK = re.compile(r"https?://\S+")


def file_item(raw: object) -> dict[str, str] | None:
    """A valid item of a files value (#24), mirror of `normalizeFileValue`: a workspace
    file `{fileId, name, type?}` or an external link `{url, name}`."""
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    cleaned = name.strip()[:MAX_FILE_NAME] if isinstance(name, str) else ""
    file_id, url, kind = raw.get("fileId"), raw.get("url"), raw.get("type")
    if isinstance(file_id, str) and _valid_id(file_id):
        item = {"fileId": file_id, "name": cleaned or "file"}
        if isinstance(kind, str) and len(kind) <= 100 and _MEDIA_TYPE.fullmatch(kind):
            item["type"] = kind
        return item
    if isinstance(url, str) and len(url) <= 2000 and _LINK.fullmatch(url):
        return {"url": url, "name": cleaned or url}
    return None


def file_items(raw: object) -> list[dict[str, str]]:
    """Valid items of a files value, without repeats, in order, up to what a page keeps."""
    return _all_file_items(raw)[:MAX_MULTI]


def _all_file_items(raw: object) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for value in raw if isinstance(raw, list) else []:
        item = file_item(value)
        key = item and (item.get("fileId") or item.get("url"))
        if item and key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


@dataclass(frozen=True, slots=True)
class OptionDef:
    id: str
    name: str
    color: str
    order: str


@dataclass(frozen=True, slots=True)
class PropertyDef:
    id: str
    name: str
    type: str
    display: str
    order: str
    options: tuple[OptionDef, ...] = ()
    # A database column every row must fill (#4), a person or relation property limited to
    # one value (#23, #318), the display of a number: see `properties.ts`.
    required: bool = False
    single: bool = False
    # The database whose rows a relation links to (#318); "" for any page.
    relation_to: str = ""
    number_format: str = "plain"
    # Expression of a formula (#94); "" for the other types.
    formula: str = ""
    # A reverse relation (#416): the database and the relation column it shows; None for
    # the other types.
    source: str | None = None
    source_property: str | None = None
    # A rollup (#417): the relation it reads, the column of the linked database and the
    # function; None for the other types, or when its definition is incomplete.
    rollup_relation: str | None = None
    rollup_column: str | None = None
    rollup_function: str | None = None
    # Set on the columns as shown (`shown_properties`): a rollup's result type ("number",
    # "date" or "text") or its error (`documents.rollup.RollupErrorCode`).
    rollup_type: str | None = None
    rollup_error: str | None = None
    # The names of the options by id.
    names: dict[str, str] = field(init=False, repr=False, compare=False, default_factory=dict)

    def __post_init__(self) -> None:
        self.names.update((o.id, o.name) for o in self.options)

    def option_name(self, option_id: object) -> str | None:
        return self.names.get(option_id) if isinstance(option_id, str) else None


def clean_property_name(name: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", name)).strip()[:MAX_PROPERTY_NAME]


def _valid_id(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _options(raw: object) -> tuple[OptionDef, ...]:
    if not isinstance(raw, Map):
        return ()
    out = []
    for option_id, entry in raw.items():
        if not isinstance(entry, Map):
            continue
        name = entry.get("name")
        cleaned = clean_property_name(name) if isinstance(name, str) else ""
        if not cleaned:
            continue
        color = entry.get("color")
        order = entry.get("order")
        out.append(
            OptionDef(
                option_id,
                cleaned,
                color if color in TAG_COLORS else "gray",
                order if isinstance(order, str) else "",
            )
        )
    return tuple(sorted(out, key=lambda o: (o.order, o.id))[:MAX_READ_OPTIONS])


def _reverse_id(kind: str, raw: object) -> str | None:
    return raw if kind == REVERSE_RELATION and isinstance(raw, str) and _valid_id(raw) else None


def _rollup_definition(kind: str, entry: Map[Any]) -> tuple[str | None, str | None, str | None]:
    """What a rollup reads and computes (`rollupOf` in TS); all None unless complete."""
    relation, column, fn = (
        entry.get("rollupRelation"),
        entry.get("rollupColumn"),
        entry.get("rollupFunction"),
    )
    if kind != ROLLUP or not all(isinstance(v, str) for v in (relation, column, fn)):
        return None, None, None
    return str(relation), str(column), str(fn)[:32]


@dataclass(frozen=True, slots=True)
class RollupState:
    """A rollup column as shown: its result type, or its error (then it has no value)."""

    type: str | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class LinkedColumns:
    """The columns of a database computed from the documents of other databases, and their
    values: reverse relations (#416, ADR 0054, `documents.reverse`) and rollups (#417, ADR
    0055, `documents.rollup`); see `documents.linked.load_linked`."""

    # Valid reverse relation column id → name shown (after the source database).
    names: Mapping[str, str] = field(default_factory=dict)
    # Row id → column id → value: ids of the source rows linking to the row (reverse
    # relation), or the result of a rollup (`PAST_LIMIT`: a linked formula has none).
    values: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # Rollup column id → its type or error; a rollup missing here (linked database not
    # loaded) is not shown.
    rollups: Mapping[str, RollupState] = field(default_factory=dict)


def shown_properties(
    props: list[PropertyDef], linked: LinkedColumns | None = None
) -> list[PropertyDef]:
    """`props` without the reverse relation columns that are not valid and the rollups
    whose linked database is not loaded (all of them when `linked` is not given), the
    valid reverse relations named after their source database, the rollups with their
    result type or error."""
    out = []
    for prop in props:
        if prop.type == REVERSE_RELATION:
            name = linked.names.get(prop.id) if linked is not None else None
            if name is not None:
                out.append(replace(prop, name=name))
        elif prop.type == ROLLUP:
            state = linked.rollups.get(prop.id) if linked is not None else None
            if state is not None:
                out.append(replace(prop, rollup_type=state.type, rollup_error=state.error))
        else:
            out.append(prop)
    return out


def database_columns(doc: Doc[Any], linked: LinkedColumns | None = None) -> list[PropertyDef]:
    """Columns of a database (or properties of a workspace) as shown: see
    `shown_properties`."""
    return shown_properties(read_properties(doc), linked)


def formula_types(props: list[PropertyDef]) -> dict[str, formula.FormulaType]:
    """Static type of the result of each formula of `props`, by property id (the
    `formulaType` of `PropertySnapshot` in TS); "any" when it does not parse or loops."""
    by_name = first_by_name(props)
    trees: dict[str, formula.Node | None] = {}
    for prop in props:
        if prop.type != "formula":
            continue
        try:
            trees[prop.id] = formula.parse_formula(prop.formula)
        except formula.FormulaError:
            trees[prop.id] = None
    known: dict[str, formula.FormulaType] = {}

    def read(name: str) -> formula.FormulaType:
        target = by_name.get(clean_property_name(name).lower())
        if target is None:
            return "any"
        if target.type == "formula":
            return known.get(target.id, "any")
        if target.type == ROLLUP:
            return (
                "number"
                if target.rollup_type == "number"
                else ("date" if target.rollup_type == "date" else "text")
            )
        kind = value_type(target.type)
        if kind == "number":
            return "number"
        if kind == "checkbox":
            return "boolean"
        if kind == "date":
            return "date"
        return "text" if target.type in PROPERTY_TYPES else "any"

    # Each formula typed once, after those it reads. Those of a cycle, or that read one, are
    # typed last, what they read and is not known yet being "any": the result does not
    # depend on where typing starts.
    order, looping = _reading_order(by_name, trees)
    for prop_id in order:
        tree = trees[prop_id]
        known[prop_id] = "any" if tree is None else formula.formula_type(tree, read)
    late = {i: formula.formula_type(tree, read) for i in looping if (tree := trees[i]) is not None}
    return {**known, **late}


def _reading_order(
    by_name: Mapping[str, PropertyDef], trees: Mapping[str, formula.Node | None]
) -> tuple[list[str], list[str]]:
    """The formulas (`trees`: by property id, None when one does not parse), each after those
    it reads; then those in a cycle or reading one, in their order."""
    reads: dict[str, set[str]] = {}
    readers: dict[str, list[str]] = {i: [] for i in trees}
    for prop_id, tree in trees.items():
        names = formula.formula_properties(tree) if tree is not None else []
        targets = (by_name.get(clean_property_name(name).lower()) for name in set(names))
        reads[prop_id] = {t.id for t in targets if t is not None and t.id in trees}
        for target in reads[prop_id]:
            readers[target].append(prop_id)
    waiting = {prop_id: len(found) for prop_id, found in reads.items()}
    order = [prop_id for prop_id, count in waiting.items() if count == 0]
    for done in order:  # grows as formulas become ready
        for reader in readers[done]:
            waiting[reader] -= 1
            if waiting[reader] == 0:
                order.append(reader)
    return order, [prop_id for prop_id, count in waiting.items() if count > 0]


def column_value_type(prop: PropertyDef, formulas: Mapping[str, str] | None = None) -> str:
    """Type a column is compared as (`columnValueType` in TS): a formula's from the type
    of its result (`formulas`, see `formula_types`), a rollup's from its result type."""
    if prop.type == ROLLUP:
        return prop.rollup_type or "text"
    if prop.type != "formula":
        return value_type(prop.type)
    kind = (formulas or {}).get(prop.id)
    if kind == "boolean":
        return "checkbox"
    return kind if kind in ("number", "date") else "text"


def read_properties(doc: Doc[Any]) -> list[PropertyDef]:
    """Workspace properties in order, malformed entries ignored."""
    out = []
    for property_id, entry in doc.get(PROPERTIES, type=Map).items():
        if not _valid_id(property_id) or not isinstance(entry, Map):
            continue
        name, kind = entry.get("name"), entry.get("type")
        cleaned = clean_property_name(name) if isinstance(name, str) else ""
        if not cleaned or not isinstance(kind, str) or not kind:
            continue
        display = entry.get("display")
        order = entry.get("order")
        rollup = _rollup_definition(kind, entry)
        out.append(
            PropertyDef(
                property_id,
                cleaned,
                kind[:32],
                display if display in ("always", "hidden") else "filled",
                order if isinstance(order, str) else "",
                _options(entry.get("options")),
                required=entry.get("required") is True and kind not in COMPUTED_TYPES,
                single=entry.get("single") is True,
                relation_to=(
                    str(entry.get("relationTo"))
                    if isinstance(entry.get("relationTo"), str)
                    and _valid_id(str(entry.get("relationTo")))
                    else ""
                ),
                number_format=(
                    str(entry.get("numberFormat"))
                    if entry.get("numberFormat") in NUMBER_FORMATS
                    else "plain"
                ),
                formula=(
                    str(entry.get("formula"))
                    if kind == "formula" and isinstance(entry.get("formula"), str)
                    else ""
                ),
                source=_reverse_id(kind, entry.get("source")),
                source_property=_reverse_id(kind, entry.get("sourceProperty")),
                rollup_relation=rollup[0],
                rollup_column=rollup[1],
                rollup_function=rollup[2],
            )
        )
    return sorted(out, key=lambda p: (p.order, p.id))[:MAX_READ_PROPERTIES]


def _is_date(value: object) -> bool:
    """A day that exists, with a time or not."""
    return (
        isinstance(value, str) and _DATE_VALUE.fullmatch(value) is not None and is_day(value[:10])
    )


def normalize_value(prop: PropertyDef, raw: object) -> Any:
    """Valid value for the property type, or None (same rules as `normalizeValue`)."""
    kind = prop.type
    if kind in ("text", "url", "email"):
        return raw[:MAX_TEXT_VALUE] if isinstance(raw, str) and raw.strip() else None
    if kind == "number":
        if isinstance(raw, bool) or not isinstance(raw, int | float):
            return None
        return raw if math.isfinite(raw) else None
    if kind == "checkbox":
        return raw if isinstance(raw, bool) else None
    if kind == "date":
        if not isinstance(raw, dict):
            return None
        start, end = raw.get("start"), raw.get("end")
        if not _is_date(start):
            return None
        if _is_date(end):
            return {"start": start, "end": end}
        return {"start": start}
    if kind == "select":
        return raw if isinstance(raw, str) and raw in prop.names else None
    if kind == "multiSelect":
        if not isinstance(raw, list):
            return None
        ids = list(dict.fromkeys(v for v in raw if isinstance(v, str) and v in prop.names))
        return ids[:MAX_MULTI] or None
    if kind == "files":
        return file_items(raw) or None
    if kind in ("person", "relation"):
        # Account ids (#23) or page ids (#318).
        if not isinstance(raw, list):
            return None
        ids = list(dict.fromkeys(v for v in raw if isinstance(v, str) and _valid_id(v)))
        return ids[:MAX_MULTI] or None
    return None


def page_titles(root: Doc[Any]) -> dict[str, str]:
    """Titles of the pages of a root document outside the trash, by id: what a relation
    shows (#318)."""
    titles: dict[str, str] = {}
    for key, entry in root.get("pages", type=Map).items():
        if not isinstance(entry, Map) or entry.get("trashedAt"):
            continue
        title = entry.get("title")
        text = str(title)[:MAX_TITLE].strip() if isinstance(title, Text | str) else ""
        titles[key] = text or tr("Untitled")
    return titles


def property_file_ids(doc: Doc[Any]) -> set[UUID]:
    """Workspace files named by the files properties of a document's pages (#24): the
    root document, or a database document for its rows. Trash included."""
    ids = [p.id for p in read_properties(doc) if p.type == "files"]
    found: set[UUID] = set()
    if not ids:
        return found
    for entry in doc.get("pages", type=Map).values():
        if not isinstance(entry, Map):
            continue
        for property_id in ids:
            for item in file_items(entry.get(PROP_PREFIX + property_id)):
                if "fileId" in item:
                    found.add(UUID(item["fileId"]))
    return found


def _time_value(ms: object) -> dict[str, str] | None:
    if isinstance(ms, bool) or not isinstance(ms, int | float) or not math.isfinite(ms) or ms <= 0:
        return None
    if ms > MAX_TIME_MS:
        return None
    moment = datetime.fromtimestamp(ms / 1000, tz=UTC)
    return {"start": moment.strftime("%Y-%m-%dT%H:%MZ")}


def _account(value: object) -> list[str] | None:
    return [value] if isinstance(value, str) and _valid_id(value) else None


def computed_value(kind: str, stamps: Map[Any] | None) -> Any:
    """Value of a computed property (ADR 0022) read from a root entry, or None."""
    if stamps is None:
        return None
    created_at, created_by = stamps.get("createdAt"), stamps.get("createdBy")
    edited_at, edited_by = stamps.get("editedAt"), stamps.get("editedBy")
    if kind == "createdTime":
        return _time_value(created_at)
    if kind == "editedTime":
        return _time_value(edited_at if edited_at is not None else created_at)
    if kind == "createdBy":
        return _account(created_by)
    if kind == "editedBy":
        return _account(edited_by if edited_by is not None else created_by)
    return None


def root_entry(root: Doc[Any], page_id: UUID) -> Map[Any] | None:
    """Entry of an item in a workspace root document, which holds its stamps."""
    entry = root.get("pages", type=Map).get(str(page_id))
    return entry if isinstance(entry, Map) else None


def _value(prop: PropertyDef, entry: Map[Any] | None, stamps: Map[Any] | None) -> Any:
    if prop.type in COMPUTED_TYPES:
        return computed_value(prop.type, stamps)
    if entry is None:
        return None
    return normalize_value(prop, _plain(entry.get(PROP_PREFIX + prop.id)))


def _formula_input(
    prop: PropertyDef,
    value: Any,
    people: Mapping[str, str],
    titles: Mapping[str, str] | None = None,
) -> formula.Value:
    """Value of a property as a formula reads it (`formulaInput` in TS)."""
    if prop.type == "checkbox":
        return value is True
    if value is None:
        return None
    if prop.type in ("text", "url", "email", "number"):
        return value  # type: ignore[no-any-return]
    if prop.type in ("date", "createdTime", "editedTime"):
        return formula.FormulaDate(value["start"])
    if prop.type == "select":
        return prop.option_name(value)
    if prop.type == "multiSelect":
        return ", ".join(name for name in (prop.option_name(v) for v in value) if name)
    if prop.type in ("person", "createdBy", "editedBy"):
        return ", ".join(people.get(v, v) for v in value)
    if prop.type in PAGE_TYPES:
        return ", ".join(t for t in ((titles or {}).get(v, "") for v in value) if t)
    if prop.type == "files":
        return ", ".join(item["name"] for item in value)
    if prop.type == ROLLUP:
        # Read as its result type: a number, a date or a text (ADR 0055).
        if isinstance(value, dict):
            return formula.FormulaDate(value["start"])
        return value  # type: ignore[no-any-return]
    return None


def formula_output(value: formula.Value) -> Any:
    """A formula's value as a property value: an empty text is no value."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return value[:MAX_TEXT_VALUE]
    if isinstance(value, formula.FormulaDate):
        return {"start": value.date}
    return _plain(value)


def formula_results(
    props: list[PropertyDef],
    values: Mapping[str, Any],
    title: str = "",
    people: Mapping[str, str] | None = None,
    now: datetime | None = None,
    titles: Mapping[str, str] | None = None,
) -> dict[str, formula.Result]:
    """Results of the formulas of a page, by property id, from its other values; the day
    and minute are UTC on the server (`PropertySnapshot.formulas` in TS)."""
    return ValueReader(props).formulas(values, title, people, now, titles)


# What the formulas of the pages read together may cost, in the units of
# `formula.MAX_WORK`, and the characters of text they may give.
MAX_READER_WORK = 1_000_000_000
MAX_READER_TEXT = 50_000_000


def first_by_name(props: Iterable[PropertyDef]) -> dict[str, PropertyDef]:
    """The properties by lowercase name; the first one wins (`byName` in TS)."""
    found: dict[str, PropertyDef] = {}
    for prop in props:
        found.setdefault(prop.name.lower(), prop)
    return found


class _PastLimit:
    """Value of a rollup that has none because the formula of a linked row is past a limit
    (`PAST_LIMIT` in TS): shown empty, and the formulas that read it are in error (#1059)."""


PAST_LIMIT = _PastLimit()


class ValueReader:
    """Reads the values of pages carrying the same properties (`database_columns`), whose
    formulas are parsed and put in order once, however many pages are read. What they
    compute for all these pages has a limit too (`MAX_READER_WORK`, `MAX_READER_TEXT`):
    past it, they give the error of a text that is too long."""

    def __init__(self, props: list[PropertyDef]) -> None:
        self.props = props
        self._work = 0
        self._text = 0
        # The formulas of the last page read by `values` that are past a limit.
        self.past_limit: frozenset[str] = frozenset()
        self._stored = [p for p in props if p.type != "formula"]
        self._linked = [p for p in props if p.type in LINKED_TYPES]
        self._by_name = first_by_name(props)
        self._parsed: dict[str, formula.Node | formula.FormulaError] = {}
        for prop in props:
            if prop.type == "formula":
                try:
                    self._parsed[prop.id] = formula.parse_formula(prop.formula)
                except formula.FormulaError as error:
                    self._parsed[prop.id] = error
        trees = {
            i: None if isinstance(tree, formula.FormulaError) else tree
            for i, tree in self._parsed.items()
        }
        order, looping = _reading_order(self._by_name, trees)
        self._order = [*order, *looping]

    def formulas(
        self,
        values: Mapping[str, Any],
        title: str = "",
        people: Mapping[str, str] | None = None,
        now: datetime | None = None,
        titles: Mapping[str, str] | None = None,
    ) -> dict[str, formula.Result]:
        """See `formula_results`."""
        moment = now or datetime.now(UTC)
        results: dict[str, formula.Result] = {}
        running: set[str] = set()

        def result(prop_id: str) -> formula.Result:
            if prop_id in results:
                return results[prop_id]
            tree = self._parsed[prop_id]
            if isinstance(tree, formula.FormulaError):
                out = formula.Result(error=tree)
            elif self._work > MAX_READER_WORK or self._text > MAX_READER_TEXT:
                out = formula.Result(error=formula.FormulaError("length"))
            else:
                running.add(prop_id)
                out = formula.run_formula(tree, context)
                running.discard(prop_id)
            results[prop_id] = out
            return out

        def read(name: str) -> formula.Value:
            target = self._by_name.get(clean_property_name(name).lower())
            if target is None:
                raise formula.FormulaError("property", name)
            if values.get(target.id) is PAST_LIMIT:
                raise formula.FormulaError("length")
            if target.type != "formula":
                return _formula_input(target, values.get(target.id), people or {}, titles)
            # Formulas are computed after those they read: only a cycle goes deep.
            if target.id in running or len(running) >= MAX_CYCLE:
                raise formula.FormulaError("cycle", target.name)
            inner = result(target.id)
            if inner.error is not None:
                raise inner.error
            return inner.value

        context = formula.Context(
            prop=read,
            title=title.strip(),
            today=moment.strftime("%Y-%m-%d"),
            now=moment.strftime("%Y-%m-%dT%H:%MZ"),
        )
        for prop_id in self._order:
            found = result(prop_id).value
            if isinstance(found, str):
                self._text += min(len(found), MAX_TEXT_VALUE)
        self._work += context.work
        return results

    def values(
        self,
        entry: Map[Any] | None,
        stamps: Map[Any] | None,
        people: Mapping[str, str] | None = None,
        titles: Mapping[str, str] | None = None,
        linked: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Every value of a page by property id, None when empty."""
        keys = set(entry.keys()) if entry is not None else set()
        values = {
            p.id: _value(p, entry, stamps)
            if p.type in COMPUTED_TYPES or PROP_PREFIX + p.id in keys
            else None
            for p in self._stored
        }
        for prop in self._linked:
            value = (linked or {}).get(prop.id)
            values[prop.id] = (
                (list(value or []) or None) if prop.type == REVERSE_RELATION else value
            )
        if self._parsed:
            title = stamps.get("title") if stamps is not None else None
            text = str(title)[:MAX_TITLE] if isinstance(title, Text | str) else ""
            results = self.formulas(values, text, people, titles=titles)
            for prop_id, result in results.items():
                values[prop_id] = None if result.error else formula_output(result.value)
            self.past_limit = frozenset(
                i for i, r in results.items() if r.error is not None and r.error.code == "length"
            )
        for prop in self._linked:
            if values[prop.id] is PAST_LIMIT:
                values[prop.id] = None
        return values


def page_properties(
    doc: Doc[Any],
    page_id: UUID,
    stamps: Map[Any] | None = None,
    people: Mapping[str, str] | None = None,
    linked: LinkedColumns | None = None,
    reader: ValueReader | None = None,
) -> list[tuple[PropertyDef, Any]]:
    """Properties a page carries (ADR 0017), in property order: the value, or None when
    the property is empty (`null`) or its value does not fit the type. Computed values
    come from `stamps`, the root entry of the page (by default, its entry in `doc`);
    formulas read people's names in `people`. A reverse relation or a rollup (`linked`,
    see `LinkedColumns`, of the database `doc`) is carried when it has a value. To read
    several pages of `doc`, give the same `reader` for all of them."""
    found = doc.get("pages", type=Map).get(str(page_id))
    own = linked.values.get(str(page_id)) if linked is not None else None
    # A row without values of its own can still be linked to.
    entry = found if isinstance(found, Map) else None
    if entry is None and not own:
        return []
    keys = set(entry.keys()) if entry is not None else set()
    if reader is None:
        reader = ValueReader(database_columns(doc, linked))
    values = reader.values(entry, stamps if stamps is not None else entry, people, linked=own)
    return [
        (prop, values[prop.id])
        for prop in reader.props
        if PROP_PREFIX + prop.id in keys
        or (prop.type in LINKED_TYPES and values[prop.id] is not None)
    ]


def page_values(
    doc: Doc[Any],
    page_id: UUID,
    stamps: Map[Any] | None = None,
    people: Mapping[str, str] | None = None,
    titles: Mapping[str, str] | None = None,
    linked: LinkedColumns | None = None,
    reader: ValueReader | None = None,
) -> list[tuple[PropertyDef, Any]]:
    """Filled properties of a page, in property order (computed values and `linked`: see
    `page_properties`; `titles`: pages' titles for relations, see `page_titles`). To read
    several pages of `doc`, give the same `reader` for all of them."""
    found = doc.get("pages", type=Map).get(str(page_id))
    own = linked.values.get(str(page_id)) if linked is not None else None
    entry = found if isinstance(found, Map) else None
    if entry is None and not own:
        return []
    if reader is None:
        reader = ValueReader(database_columns(doc, linked))
    values = reader.values(entry, stamps if stamps is not None else entry, people, titles, own)
    return [(prop, values[prop.id]) for prop in reader.props if values[prop.id] is not None]


def _plain(value: object) -> object:
    """pycrdt returns JSON values as Python values already; floats stay floats."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        return int(value)
    return value


def readable_value(
    prop: PropertyDef,
    value: Any,
    people: Mapping[str, str] | None = None,
    titles: Mapping[str, str] | None = None,
) -> Any:
    """Value for an export (YAML front matter, CSV): option names instead of ids, people's
    names (`people`: account id → name; never an e-mail) instead of account ids, pages'
    titles (`titles`, see `page_titles`) instead of page ids; a page deleted since is
    left out."""
    if prop.type in ("person", "createdBy", "editedBy"):
        return [(people or {}).get(v) or former_member() for v in value]
    if prop.type in PAGE_TYPES:
        if titles is None:
            return list(value)
        return [titles[v] for v in value if v in titles]
    if prop.type == "files":
        return [item["name"] for item in value]
    if prop.type == "select":
        return prop.option_name(value)
    if prop.type == "multiSelect":
        return [name for name in (prop.option_name(v) for v in value) if name]
    if prop.type == "formula":
        return _date_text(value["start"]) if isinstance(value, dict) else value
    if prop.type in ("date", "createdTime", "editedTime") or (
        prop.type == ROLLUP and isinstance(value, dict)
    ):
        start = _date_text(value["start"])
        return f"{start}/{_date_text(value['end'])}" if "end" in value else start
    return value


def _date_text(value: str) -> str:
    return value[:-1] + ":00Z" if "T" in value else value


# --- Import -----------------------------------------------------------------------


@dataclass(slots=True)
class Losses:
    """What an import could not write whole (#1220), for its report: the number of values,
    by property."""

    choices: Counter[str] = field(default_factory=Counter)
    properties: Counter[str] = field(default_factory=Counter)
    texts: Counter[str] = field(default_factory=Counter)
    # Past what a page keeps of one property (#1239).
    values: Counter[str] = field(default_factory=Counter)

    def warnings(self) -> list[str]:
        out = [
            tr(
                "{name}: {count} value(s) left out, past the {limit} choices of a property",
                name=name,
                count=count,
                limit=MAX_OPTIONS,
            )
            for name, count in self.choices.items()
        ]
        out += [
            tr(
                "{name}: {count} value(s) left out, past the limit of {limit} properties",
                name=name,
                count=count,
                limit=MAX_PROPERTIES,
            )
            for name, count in self.properties.items()
        ]
        out += [
            tr(
                "{name}: {count} value(s) left out, past the {limit} values of a page",
                name=name,
                count=count,
                limit=MAX_MULTI,
            )
            for name, count in self.values.items()
        ]
        out += [
            tr(
                "{name}: {count} text(s) cut after {limit} characters",
                name=name,
                count=count,
                limit=MAX_TEXT_VALUE,
            )
            for name, count in self.texts.items()
        ]
        return out


class PropertyWriter:
    """Resolves planned values against the workspace properties, creating what is
    missing. Use inside a transaction of `doc`. `losses` receives what does not fit."""

    def __init__(self, doc: Doc[Any], losses: Losses | None = None) -> None:
        self._losses = losses if losses is not None else Losses()
        self._map = doc.get(PROPERTIES, type=Map)
        self._defs = {(p.name.lower(), p.type): p.id for p in read_properties(doc)}
        self._names = {p.name.lower(): p.type for p in read_properties(doc)}
        existing = read_properties(doc)
        self._options: dict[str, dict[str, str]] = {
            p.id: {o.name.lower(): o.id for o in p.options} for p in existing
        }
        self._option_last: dict[str, str] = {
            p.id: max((o.order for o in p.options), default="") for p in existing
        }
        self._count = len(self._defs)
        self._last = max((p.order for p in read_properties(doc)), default="")

    def _order_after(self, key: str) -> str:
        from trameo.documents.tree import order_after

        return order_after(key or None)

    def property(self, name: str, kind: str, property_id: str | None = None) -> str | None:
        """The property with this name and type, else a new one (with `property_id` when
        given and free). Reverse relations and rollups are added by the application, with
        what they read (ADR 0054, ADR 0055): only `linked_column` creates them."""
        if kind in LINKED_TYPES:
            return None
        return self._property(name, kind, property_id)

    def linked_column(self, column: PlannedColumn) -> str | None:
        """A reverse relation or rollup column of an imported database (#418), whose
        definition names columns by the ids the source chose (`PlannedColumn.property_id`).
        Only for a database document the import has just created: the other callers use
        `property`, which refuses these types."""
        if column.type == REVERSE_RELATION:
            source = str(column.source) if column.source is not None else ""
            definition = {"source": source, "sourceProperty": column.source_property or ""}
        elif column.type == ROLLUP:
            if column.rollup_function not in ROLLUP_FUNCTIONS:
                return None
            definition = {
                "rollupRelation": column.rollup_relation or "",
                "rollupColumn": column.rollup_column or "",
                "rollupFunction": column.rollup_function,
            }
        else:
            return None
        if not all(_valid_id(str(v)) for k, v in definition.items() if k != "rollupFunction"):
            return None
        if (clean_property_name(column.name).lower(), column.type) in self._defs:
            return None  # one per name and type, like the other columns
        property_id = self._property(column.name, column.type, column.property_id)
        if property_id is None:
            return None
        entry = self._map[property_id]
        for key, value in definition.items():
            entry[key] = value
        return property_id

    def _property(self, name: str, kind: str, property_id: str | None) -> str | None:
        cleaned = clean_property_name(name)
        if not cleaned or kind not in PROPERTY_TYPES:
            return None
        found = self._defs.get((cleaned.lower(), kind))
        if found is not None:
            return found
        # Same name, other type: keep both, the new one named after its type.
        if cleaned.lower() in self._names:
            cleaned = clean_property_name(f"{cleaned} ({type_label(kind)})")
            found = self._defs.get((cleaned.lower(), kind))
            if found is not None:
                return found
        if self._count >= MAX_PROPERTIES:
            return None
        if property_id is None or not _valid_id(property_id) or property_id in self._map:
            property_id = str(uuid.uuid4())
        self._last = self._order_after(self._last)
        entry: dict[str, Any] = {
            "name": cleaned,
            "type": kind,
            "order": self._last,
            "createdAt": float(time.time() * 1000),
        }
        if kind in SELECT_TYPES:
            entry["options"] = Map()
        self._map[property_id] = Map(entry)
        self._defs[(cleaned.lower(), kind)] = property_id
        self._names[cleaned.lower()] = kind
        self._options[property_id] = {}
        self._option_last[property_id] = ""
        self._count += 1
        return property_id

    def by_name(self, name: str, kind: str) -> str | None:
        """The property with this name whatever its type (an empty value fits any), else
        a new one of type `kind`."""
        cleaned = clean_property_name(name)
        existing = self._names.get(cleaned.lower())
        if existing is not None:
            return self._defs.get((cleaned.lower(), existing))
        return self.property(name, kind)

    def option(self, property_id: str, name: str, color: str | None) -> str | None:
        cleaned = clean_property_name(name)
        known = self._options[property_id]
        if not cleaned:
            return None
        if cleaned.lower() in known:
            return known[cleaned.lower()]
        if len(known) >= MAX_OPTIONS:
            return None
        options = self._map[property_id]["options"]
        option_id = str(uuid.uuid4())
        palette = TAG_COLORS[1:]
        order = self._order_after(self._option_last.get(property_id, ""))
        self._option_last[property_id] = order
        options[option_id] = Map(
            {
                "name": cleaned,
                "color": color if color in TAG_COLORS else palette[len(known) % len(palette)],
                "order": order,
            }
        )
        known[cleaned.lower()] = option_id
        return option_id

    def _choice(self, property_id: str, item: PlannedValue, name: object) -> str | None:
        """The option of a planned value; counted as lost past the most choices."""
        found = self.option(property_id, str(name), item.colors.get(str(name)))
        if found is None and clean_property_name(str(name)):
            self._losses.choices[item.name] += 1
        return found

    def _kept(self, name: str, values: list[Any]) -> list[Any] | None:
        """The values a page keeps; the others are counted as lost."""
        if len(values) > MAX_MULTI:
            self._losses.values[name] += len(values) - MAX_MULTI
        return values[:MAX_MULTI] or None

    def values(self, planned: list[PlannedValue]) -> dict[str, Any]:
        """`prop:` keys and values for a page entry."""
        out: dict[str, Any] = {}
        for item in planned:
            if item.value is None:
                # Carried empty (ADR 0017): the page has the property, with no value yet.
                empty_id = self.by_name(item.name, item.type)
                if empty_id is not None:
                    out.setdefault(PROP_PREFIX + empty_id, None)
                continue
            property_id = self.property(item.name, item.type)
            if property_id is None:
                if self._count >= MAX_PROPERTIES:
                    self._losses.properties[item.name] += 1
                continue
            value: Any = item.value
            if item.type == "select":
                value = self._choice(property_id, item, value)
            elif item.type == "multiSelect":
                ids = [self._choice(property_id, item, v) for v in value]
                value = self._kept(item.name, list(dict.fromkeys(i for i in ids if i)))
            elif item.type in ("text", "url", "email"):
                if len(str(value)) > MAX_TEXT_VALUE:
                    self._losses.texts[item.name] += 1
                value = str(value)[:MAX_TEXT_VALUE] if str(value).strip() else None
            elif item.type == "files":
                value = self._kept(item.name, _all_file_items(value))
            elif item.type in ("person", "relation"):
                # Account ids, resolved by the import before writing (#23); page ids (#318).
                ids = (
                    [str(v) for v in value if _valid_id(str(v))] if isinstance(value, list) else []
                )
                value = self._kept(item.name, list(dict.fromkeys(ids)))
            value = storable(value)
            if value is not None:
                out[PROP_PREFIX + property_id] = value
        return out


def write_database(
    doc: Doc[Any],
    columns: list[PlannedColumn],
    rows: list[tuple[UUID, list[PlannedValue]]],
    views: list[PlannedView] | None = None,
    losses: Losses | None = None,
) -> None:
    """Fills a new database document (ADR 0016): its columns, in order, the values of
    each row, then its views. Every column is shown on the row pages (`display: always`).
    Relation columns link to the planned database `relation_to`; reverse relation and
    rollup columns (#418) name the columns they read by their planned ids, and store no
    value."""
    with doc.transaction(origin="import"):
        writer = PropertyWriter(doc, losses)
        ids: dict[str, str] = {"title": "title"}
        for column in columns:
            if column.type in LINKED_TYPES:
                property_id = writer.linked_column(column)
            else:
                property_id = writer.property(column.name, column.type, column.property_id)
            if property_id is None:
                continue
            ids.setdefault(column.name, property_id)
            if column.type == "relation" and column.relation_to is not None:
                doc.get(PROPERTIES, type=Map)[property_id]["relationTo"] = str(column.relation_to)
            if column.type == "number" and column.number_format in NUMBER_FORMATS[1:]:
                doc.get(PROPERTIES, type=Map)[property_id]["numberFormat"] = column.number_format
            if column.type not in SELECT_TYPES:
                continue
            for name, color in column.options:
                writer.option(property_id, name, color)
        pages = doc.get("pages", type=Map)
        for row_id, values in rows:
            pages[str(row_id)] = Map(writer.values(values))
        for entry in doc.get(PROPERTIES, type=Map).values():
            if isinstance(entry, Map):
                entry["display"] = "always"
        types = {column.name: column.type for column in columns}
        _write_views(doc, views or [], ids, lambda f: _filter(writer, ids, types, f))


# Mirror of `VIEW_TYPES` in `packages/workspace/src/views.ts`.
VIEW_TYPES = ("table", "list", "board", "gallery", "calendar", "record", "chart")
# Mirror of `FILTER_OPS` in `packages/workspace/src/views.ts`.
FILTER_OPS = (
    "contains",
    "notContains",
    "is",
    "isNot",
    "empty",
    "notEmpty",
    "gt",
    "lt",
    "gte",
    "lte",
    "before",
    "after",
    "checked",
    "unchecked",
)
_NO_VALUE = ("empty", "notEmpty", "checked", "unchecked")


def _filter(
    writer: PropertyWriter, ids: dict[str, str], types: dict[str, str], planned: PlannedFilter
) -> dict[str, Any] | None:
    """A planned filter as stored in a view, or None when its column or option is missing."""
    property_id = ids.get(planned.column)
    if property_id is None or planned.op not in FILTER_OPS:
        return None
    out: dict[str, Any] = {"property": property_id, "op": planned.op}
    if planned.op in _NO_VALUE:
        return out
    value = planned.value
    if value is None or value == "":
        return None
    if types.get(planned.column) in SELECT_TYPES:
        value = writer.option(property_id, str(value), None)
        if value is None:
            return None
    elif isinstance(value, float) and value.is_integer():
        value = int(value)
    out["value"] = value
    return out


def _write_views(
    doc: Doc[Any],
    views: list[PlannedView],
    ids: dict[str, str],
    to_filter: Callable[[PlannedFilter], dict[str, Any] | None] | None = None,
) -> None:
    """Views of an imported database (`packages/workspace/src/views.ts`). Columns are
    matched by name; a column that was not created is left out of the view, and so are
    the sorts and filters that use it."""
    from trameo.documents.tree import order_after

    target = doc.get("views", type=Map)
    order: str | None = None
    for view in views[:50]:
        if view.type not in VIEW_TYPES:
            continue
        order = order_after(order)
        entry: dict[str, Any] = {
            "name": view.name.strip()[:80],
            "type": view.type,
            "order": order,
            "sorts": [
                {"property": ids[column], "direction": direction}
                for column, direction in view.sorts
                if column in ids and direction in ("asc", "desc")
            ],
            "filters": [f for f in (to_filter(p) for p in view.filters if to_filter) if f],
            "hidden": [ids[n] for n in view.hidden if n in ids],
            "widths": Map({ids[n]: float(w) for n, w in view.widths if n in ids}),
        }
        if view.group in ids:
            entry["group"] = ids[view.group]
        if view.date in ids:
            entry["date"] = ids[view.date]
        target[str(uuid.uuid4())] = Map(entry)
