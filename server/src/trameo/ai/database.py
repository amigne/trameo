"""Databases proposed by the assistant (#278, ADR 0042).

When the person asks for a database, the model answers with a fenced block in the language
`trameo-database` holding a JSON description: name, columns, sample rows and a view. This
module finds that block in an answer and turns it into a clean description, checked against
the property rules of ADR 0014; the person's application creates the database from it when
they accept. Values are given by column name, options by name: ids are made on creation.

The limits mirror `server/src/trameo/documents/properties.py` and `properties.ts`, which
this module may not import (business modules are independent). Formula columns (#284) are
checked by a function the caller gives, that reads the language of ADR 0040.
"""

import json
import math
import re
from collections.abc import Callable
from typing import Any, Final, Literal, cast

from pydantic import BaseModel, Field

FENCE = "trameo-database"

# Types the assistant may give a column.
COLUMN_TYPES = (
    "text",
    "formula",
    "number",
    "checkbox",
    "date",
    "select",
    "multiSelect",
    "url",
    "email",
    "person",
    "files",
    "createdTime",
    "editedTime",
    "createdBy",
    "editedBy",
)
# Types whose values the assistant cannot give: accounts, files, and computed ones.
NO_VALUES = (
    "person",
    "relation",
    "files",
    "formula",
    "createdTime",
    "editedTime",
    "createdBy",
    "editedBy",
)
# Longest formula, as in `formula.py` and `formula.ts`.
MAX_FORMULA = 2000

FormulaCheck = Callable[[str], list[str]]
"""Reads a formula: the names of the columns it reads (`prop("…")`); raises `ValueError`
when it cannot be read."""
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
TAG_COLORS = ("gray", "red", "orange", "yellow", "green", "blue", "purple", "pink")
VIEW_TYPES = ("table", "list", "board", "gallery", "calendar")

MAX_NAME = 200
MAX_COLUMN_NAME = 80
MAX_COLUMNS = 30
MAX_OPTIONS = 50
MAX_ROWS = 50
MAX_TEXT_VALUE = 2000
MAX_TITLE = 500

_FENCED = re.compile(rf"```{FENCE}[ \t]*\n(.*?)(?:\n```|\Z)", re.DOTALL)
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?")
_URL = re.compile(r"https?://\S+")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# The title column of every database: a column of that name would repeat it.
_TITLE_NAMES = {"name", "nom", "title", "titre"}


class BadDatabase(ValueError):
    """The answer holds a database block that cannot be used."""


Color = Literal["gray", "red", "orange", "yellow", "green", "blue", "purple", "pink"]


class OptionSpec(BaseModel):
    name: str
    color: Color


class ColumnSpec(BaseModel):
    name: str
    type: Literal[
        "text",
        "formula",
        "number",
        "checkbox",
        "date",
        "select",
        "multiSelect",
        "url",
        "email",
        "person",
        "files",
        "createdTime",
        "editedTime",
        "createdBy",
        "editedBy",
    ]
    options: list[OptionSpec] = Field(default_factory=list, description="select, multiSelect.")
    format: str | None = Field(default=None, description="number: a format other than plain.")
    formula: str | None = Field(
        default=None, description="formula: its expression, in the language of ADR 0040."
    )


class RowSpec(BaseModel):
    title: str
    values: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "By column name: text, number, boolean, a date value {start, end?}, an option "
            "name (select) or option names (multiSelect)."
        ),
    )


class ViewSpec(BaseModel):
    type: Literal["table", "list", "board", "gallery", "calendar"] = "table"
    group: str | None = Field(default=None, description="board: the select column.")
    date: str | None = Field(default=None, description="calendar: the date column.")


class DatabaseSpec(BaseModel):
    """A database the assistant proposes, checked."""

    name: str
    columns: list[ColumnSpec]
    rows: list[RowSpec]
    view: ViewSpec


def find_block(text: str) -> str | None:
    """The JSON of the first database block of an answer, or None."""
    found = _FENCED.search(text)
    return found.group(1) if found else None


def database_of(text: str, check_formula: FormulaCheck | None = None) -> DatabaseSpec | None:
    """The database an answer proposes; None when it proposes none. Raises `BadDatabase`
    when its block cannot be read or holds no column. Without `check_formula`, formula
    columns are left out."""
    block = find_block(text)
    if block is None:
        return None
    try:
        raw = json.loads(block)
    except ValueError as exc:
        raise BadDatabase("not JSON") from exc
    return normalize(raw, check_formula)


def _text(raw: object, limit: int) -> str:
    return " ".join(raw.split())[:limit] if isinstance(raw, str) else ""


def _type(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    aliases = {
        "multiselect": "multiSelect",
        "multi_select": "multiSelect",
        "status": "select",
        "boolean": "checkbox",
        "createdtime": "createdTime",
        "editedtime": "editedTime",
        "createdby": "createdBy",
        "editedby": "editedBy",
    }
    kind = aliases.get(raw.strip().lower(), raw.strip())
    return kind if kind in COLUMN_TYPES else None


def _options(raw: object) -> list[OptionSpec]:
    out: list[OptionSpec] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        name = _text(item.get("name") if isinstance(item, dict) else item, MAX_COLUMN_NAME)
        if not name or name.casefold() in seen:
            continue
        color = item.get("color") if isinstance(item, dict) else None
        if color not in TAG_COLORS:
            # The colors in turn, gray left for options without meaning.
            color = TAG_COLORS[1 + len(out) % (len(TAG_COLORS) - 1)]
        seen.add(name.casefold())
        out.append(OptionSpec(name=name, color=cast(Color, color)))
        if len(out) == MAX_OPTIONS:
            break
    return out


def _column(raw: object) -> ColumnSpec | None:
    if not isinstance(raw, dict):
        return None
    name = _text(raw.get("name"), MAX_COLUMN_NAME)
    kind = _type(raw.get("type"))
    if not name or kind is None:
        return None
    options = _options(raw.get("options")) if kind in ("select", "multiSelect") else []
    fmt = raw.get("format") if kind == "number" else None
    if isinstance(fmt, str) and fmt.upper() in NUMBER_FORMATS:
        fmt = fmt.upper()
    formula = None
    if kind == "formula":
        given = raw.get("formula", raw.get("expression"))
        formula = given.strip() if isinstance(given, str) else ""
        if not formula or len(formula) > MAX_FORMULA:
            return None
    return ColumnSpec(
        name=name,
        type=kind,  # type: ignore[arg-type]
        options=options,
        format=fmt if fmt in NUMBER_FORMATS[1:] else None,
        formula=formula,
    )


def _date(raw: object) -> dict[str, str] | None:
    def one(value: object) -> str | None:
        if not isinstance(value, str):
            return None
        found = _DATE.fullmatch(value.strip().removesuffix("Z"))
        if not found:
            return None
        day, time = found.groups()
        return f"{day}T{time}Z" if time else day

    if isinstance(raw, dict):
        start, end = one(raw.get("start")), one(raw.get("end"))
    else:
        start, end = one(raw), None
    if start is None:
        return None
    return {"start": start, "end": end} if end else {"start": start}


def _value(column: ColumnSpec, raw: object) -> Any:
    """The value of a cell, or None. Options are named; an unknown one is added."""
    if column.type in NO_VALUES or raw is None:
        return None
    return _VALUES.get(column.type, _picked_options)(column, raw)


def _text_value(_column: ColumnSpec, raw: object) -> str | None:
    if isinstance(raw, bool) or not isinstance(raw, str | int | float):
        return None
    return str(raw).strip()[:MAX_TEXT_VALUE] or None


def _matching(pattern: re.Pattern[str]) -> Callable[[ColumnSpec, object], str | None]:
    def read(_column: ColumnSpec, raw: object) -> str | None:
        return raw.strip() if isinstance(raw, str) and pattern.fullmatch(raw.strip()) else None

    return read


def _number(_column: ColumnSpec, raw: object) -> int | float | None:
    if isinstance(raw, str):
        try:
            raw = float(raw.replace(",", ".").replace(" ", "").rstrip("%"))
        except ValueError:
            return None
    if isinstance(raw, bool) or not isinstance(raw, int | float) or not math.isfinite(raw):
        return None
    return int(raw) if isinstance(raw, float) and raw.is_integer() else raw


def _checkbox(_column: ColumnSpec, raw: object) -> bool | None:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().lower() in ("true", "yes", "oui", "vrai", "x"):
        return True
    return False if isinstance(raw, str) else None


def _picked_options(column: ColumnSpec, raw: object) -> str | list[str] | None:
    """Select and multi-select: the options named, added when unknown."""
    names = raw if isinstance(raw, list) else [raw]
    picked: list[str] = []
    for item in names:
        name = _text(item, MAX_COLUMN_NAME)
        if not name:
            continue
        option = next((o for o in column.options if o.name.casefold() == name.casefold()), None)
        if option is None:
            if len(column.options) >= MAX_OPTIONS:
                continue
            color = TAG_COLORS[1 + len(column.options) % (len(TAG_COLORS) - 1)]
            option = OptionSpec(name=name, color=cast(Color, color))
            column.options.append(option)
        if option.name not in picked:
            picked.append(option.name)
    if not picked:
        return None
    return picked[0] if column.type == "select" else picked


# How a cell of each column type is read (#571); the others hold options.
_VALUES: Final[dict[str, Callable[[ColumnSpec, object], Any]]] = {
    "text": _text_value,
    "url": _matching(_URL),
    "email": _matching(_EMAIL),
    "number": _number,
    "checkbox": _checkbox,
    "date": lambda _column, raw: _date(raw),
}


def _formulas(columns: list[ColumnSpec], check: FormulaCheck | None) -> list[ColumnSpec]:
    """The columns without the formulas that cannot be used: unreadable, reading a column
    the proposal does not have, or reading themselves through other formulas."""
    names = {c.name.casefold() for c in columns}
    reads: dict[str, set[str]] = {}
    for column in columns:
        if column.type != "formula" or column.formula is None:
            continue
        if check is None:
            continue
        try:
            read = {name.casefold() for name in check(column.formula)}
        except ValueError:
            continue
        if read <= names:
            reads[column.name.casefold()] = read

    # A formula is kept when every formula it reads is kept and it is on no cycle.
    state: dict[str, bool] = {}

    def kept(name: str, path: frozenset[str]) -> bool:
        if name in state:
            return state[name]
        if name in path:
            return False
        ok = name in reads and all(
            kept(other, path | {name}) for other in reads[name] if _is_formula(columns, other)
        )
        state[name] = ok
        return ok

    return [c for c in columns if c.type != "formula" or kept(c.name.casefold(), frozenset())]


def _is_formula(columns: list[ColumnSpec], name: str) -> bool:
    return any(c.name.casefold() == name and c.type == "formula" for c in columns)


def normalize(raw: object, check_formula: FormulaCheck | None = None) -> DatabaseSpec:
    """A clean database from what the model wrote: unknown columns, types and values are
    left out, and formulas that cannot be used. Raises `BadDatabase` when no column is
    left."""
    if not isinstance(raw, dict):
        raise BadDatabase("not an object")
    columns: list[ColumnSpec] = []
    seen: set[str] = set()
    given_columns = raw.get("columns")
    for item in given_columns if isinstance(given_columns, list) else []:
        column = _column(item)
        if column is None or column.name.casefold() in seen | _TITLE_NAMES:
            continue
        seen.add(column.name.casefold())
        columns.append(column)
        if len(columns) == MAX_COLUMNS:
            break
    columns = _formulas(columns, check_formula)
    if not columns:
        raise BadDatabase("no column")
    by_name = {c.name.casefold(): c for c in columns}
    rows: list[RowSpec] = []
    given_rows = raw.get("rows")
    for item in given_rows if isinstance(given_rows, list) else []:
        if not isinstance(item, dict):
            continue
        title = _text(item.get("title", item.get("name", "")), MAX_TITLE)
        values: dict[str, Any] = {}
        given = item.get("values")
        for key, value in (given if isinstance(given, dict) else {}).items():
            column = by_name.get(str(key).strip().casefold())
            if column is None:
                continue
            cell = _value(column, value)
            if cell is not None:
                values[column.name] = cell
        if title or values:
            rows.append(RowSpec(title=title, values=values))
        if len(rows) == MAX_ROWS:
            break
    view = _view(raw.get("view"), columns)
    name = _text(raw.get("name"), MAX_NAME)
    return DatabaseSpec(name=name, columns=columns, rows=rows, view=view)


def _view(raw: object, columns: list[ColumnSpec]) -> ViewSpec:
    """The first view: a board needs a select column, a calendar a date column; else a
    table."""
    given = raw if isinstance(raw, dict) else {"type": raw}
    kind = given.get("type")
    kind = kind.strip().lower() if isinstance(kind, str) else "table"
    wanted = _text(given.get("group") or given.get("date") or "", MAX_COLUMN_NAME)

    def column(of: str) -> str | None:
        fits = [c for c in columns if c.type == of]
        named = next((c for c in fits if c.name.casefold() == wanted.casefold()), None)
        chosen = named or (fits[0] if fits else None)
        return chosen.name if chosen else None

    if kind == "board":
        group = column("select")
        return ViewSpec(type="board", group=group) if group else ViewSpec()
    if kind == "calendar":
        date = column("date")
        return ViewSpec(type="calendar", date=date) if date else ViewSpec()
    if kind in ("list", "gallery"):
        return ViewSpec(type=kind)  # type: ignore[arg-type]
    return ViewSpec()
