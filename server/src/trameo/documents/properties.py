"""Page properties (ADR 0014): definitions in the workspace root document, one value per
page. Mirror of `packages/workspace/src/properties.ts`; both sides must agree.

    properties: Map<property_id, Map>
      name       str    display name
      type       str    `PROPERTY_TYPES`; unknown types are kept, their values ignored
      display    str    `always`, `filled` (default, not written) or `hidden`
      order      str    fractional order key
      createdAt  float  ms
      options    Map<option_id, Map{name, color, order}>   select / multiSelect choices
    pages[id]["prop:<property_id>"] = value

The server only reads values (export, future projection) and writes them on import.
"""

import math
import re
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map

PROPERTIES = "properties"
PROP_PREFIX = "prop:"
PROPERTY_TYPES = ("text", "number", "checkbox", "date", "select", "multiSelect", "url", "email")
SELECT_TYPES = ("select", "multiSelect")
# Type names shown to people (same as the web app); TODO(#13): translate.
TYPE_LABELS = {
    "text": "texte",
    "number": "nombre",
    "checkbox": "case à cocher",
    "date": "date",
    "select": "sélection",
    "multiSelect": "sélection multiple",
    "url": "lien",
    "email": "courriel",
}
TAG_COLORS = ("gray", "red", "orange", "yellow", "green", "blue", "purple", "pink")
MAX_PROPERTIES = 200
MAX_PROPERTY_NAME = 80
MAX_OPTIONS = 200
MAX_TEXT_VALUE = 2000
MAX_MULTI = 50

_DATE_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}Z)?")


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

    def option_name(self, option_id: object) -> str | None:
        return next((o.name for o in self.options if o.id == option_id), None)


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
    return tuple(sorted(out, key=lambda o: (o.order, o.id)))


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
        out.append(
            PropertyDef(
                property_id,
                cleaned,
                kind[:32],
                display if display in ("always", "hidden") else "filled",
                order if isinstance(order, str) else "",
                _options(entry.get("options")),
            )
        )
    return sorted(out, key=lambda p: (p.order, p.id))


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
        if not isinstance(start, str) or not _DATE_VALUE.fullmatch(start):
            return None
        if isinstance(end, str) and _DATE_VALUE.fullmatch(end):
            return {"start": start, "end": end}
        return {"start": start}
    known = {o.id for o in prop.options}
    if kind == "select":
        return raw if isinstance(raw, str) and raw in known else None
    if kind == "multiSelect":
        if not isinstance(raw, list):
            return None
        ids = list(dict.fromkeys(v for v in raw if isinstance(v, str) and v in known))
        return ids[:MAX_MULTI] or None
    return None


def page_values(doc: Doc[Any], page_id: UUID) -> list[tuple[PropertyDef, Any]]:
    """Filled properties of a page, in property order."""
    entry = doc.get("pages", type=Map).get(str(page_id))
    if not isinstance(entry, Map):
        return []
    out = []
    for prop in read_properties(doc):
        value = normalize_value(prop, _plain(entry.get(PROP_PREFIX + prop.id)))
        if value is not None:
            out.append((prop, value))
    return out


def _plain(value: object) -> object:
    """pycrdt returns JSON values as Python values already; floats stay floats."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        return int(value)
    return value


def readable_value(prop: PropertyDef, value: Any) -> Any:
    """Value for an export (YAML front matter): option names instead of ids."""
    if prop.type == "select":
        return prop.option_name(value)
    if prop.type == "multiSelect":
        return [name for name in (prop.option_name(v) for v in value) if name]
    if prop.type == "date":
        start = _date_text(value["start"])
        return f"{start}/{_date_text(value['end'])}" if "end" in value else start
    return value


def _date_text(value: str) -> str:
    return value[:-1] + ":00Z" if "T" in value else value


# --- Import -----------------------------------------------------------------------


@dataclass(slots=True)
class PlannedValue:
    """A property value to write on import. Select values are option names; the
    property and its options are reused by name (and type), or created."""

    name: str
    type: str
    value: Any
    # Option name → color, for select types (Notion colors).
    colors: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PlannedColumn:
    """A column of an imported database (#17), created even when no row fills it.
    Options are (name, color) pairs, in their order."""

    name: str
    type: str
    options: tuple[tuple[str, str | None], ...] = ()


def date_value(value: object) -> str | None:
    """A YAML / Python date or datetime → stored date value."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.strftime("%Y-%m-%dT%H:%MZ")
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and _DATE_VALUE.fullmatch(value):
        return value
    return None


class PropertyWriter:
    """Resolves planned values against the workspace properties, creating what is
    missing. Use inside a transaction of `doc`."""

    def __init__(self, doc: Doc[Any]) -> None:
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
        self.skipped: set[str] = set()

    def _order_after(self, key: str) -> str:
        from trameo.documents.tree import order_after

        return order_after(key or None)

    def property(self, name: str, kind: str) -> str | None:
        cleaned = clean_property_name(name)
        if not cleaned or kind not in PROPERTY_TYPES:
            return None
        found = self._defs.get((cleaned.lower(), kind))
        if found is not None:
            return found
        # Same name, other type: keep both, the new one named after its type.
        if cleaned.lower() in self._names:
            cleaned = clean_property_name(f"{cleaned} ({TYPE_LABELS[kind]})")
            found = self._defs.get((cleaned.lower(), kind))
            if found is not None:
                return found
        if self._count >= MAX_PROPERTIES:
            self.skipped.add(name)
            return None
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

    def values(self, planned: list[PlannedValue]) -> dict[str, Any]:
        """`prop:` keys and values for a page entry."""
        out: dict[str, Any] = {}
        for item in planned:
            property_id = self.property(item.name, item.type)
            if property_id is None:
                continue
            value: Any = item.value
            if item.type == "select":
                value = self.option(property_id, str(value), item.colors.get(str(value)))
            elif item.type == "multiSelect":
                ids = [self.option(property_id, str(v), item.colors.get(str(v))) for v in value]
                value = list(dict.fromkeys(i for i in ids if i)) or None
            elif item.type in ("text", "url", "email"):
                value = str(value)[:MAX_TEXT_VALUE] if str(value).strip() else None
            if value is not None:
                out[PROP_PREFIX + property_id] = value
        return out


def write_database(
    doc: Doc[Any],
    columns: list[PlannedColumn],
    rows: list[tuple[UUID, list[PlannedValue]]],
) -> None:
    """Fills a new database document (ADR 0016): its columns, in order, then the values
    of each row. Every column is shown on the row pages (`display: always`)."""
    with doc.transaction(origin="import"):
        writer = PropertyWriter(doc)
        for column in columns:
            property_id = writer.property(column.name, column.type)
            if property_id is None or column.type not in SELECT_TYPES:
                continue
            for name, color in column.options:
                writer.option(property_id, name, color)
        pages = doc.get("pages", type=Map)
        for row_id, values in rows:
            pages[str(row_id)] = Map(writer.values(values))
        for entry in doc.get(PROPERTIES, type=Map).values():
            if isinstance(entry, Map):
                entry["display"] = "always"
