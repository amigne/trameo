"""Values shared by the import (`trameo.transfer`) and the documents (`trameo.documents`):
what a source plans to write (page property values, database columns, a cover), with
no behaviour of either module. Here so that neither module imports the other."""

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

DEFAULT_COVER_POSITION = 50.0
MAX_COVER_URL = 2000
_DATE_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}Z)?")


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
class PlannedPerson:
    """A person named by a source (#23), matched to a member of the workspace by the
    import: by e-mail, else by name. `source_id` names it in the report when it has
    neither (AFFiNE gives only its own user ids)."""

    name: str | None = None
    email: str | None = None
    source_id: str | None = None

    @property
    def label(self) -> str:
        return self.name or self.email or self.source_id or "?"


@dataclass(frozen=True, slots=True)
class PlannedColumn:
    """A column of an imported database (#17), created even when no row fills it.
    Options are (name, color) pairs, in their order."""

    name: str
    type: str
    options: tuple[tuple[str, str | None], ...] = ()
    # Display of a number column ("plain", "thousands", "percent" or a currency code).
    number_format: str = "plain"
    # Id of the property, chosen by the source so that columns of other databases of the
    # import can name it (#418); None: a new id when written.
    property_id: str | None = None
    # relation: the planned database it links to (ADR 0014, #318).
    relation_to: UUID | None = None
    # reverseRelation (ADR 0054): the planned database holding the relation it shows, and
    # the `property_id` of that relation column.
    source: UUID | None = None
    source_property: str | None = None
    # rollup (ADR 0055): the `property_id` of the relation (or reverse relation) column it
    # reads, the `property_id` of the column of the linked database, and the function.
    rollup_relation: str | None = None
    rollup_column: str | None = None
    rollup_function: str | None = None


@dataclass(frozen=True, slots=True)
class PlannedFilter:
    """A filter of an imported view (`packages/workspace/src/views.ts`). `column` is named
    as in the plan's `PlannedColumn`s ("title" for the row title); a select value is an
    option name, matched to the option id when the view is written."""

    column: str
    op: str
    value: str | float | None = None


@dataclass(frozen=True, slots=True)
class PlannedView:
    """A view of an imported database (ADR 0016). Columns are named as in the plan's
    `PlannedColumn`s; "title" is the row title."""

    name: str
    type: str  # table | list | board | gallery | calendar
    hidden: tuple[str, ...] = ()
    group: str | None = None
    date: str | None = None
    widths: tuple[tuple[str, int], ...] = ()
    # (column, "asc" | "desc"), applied in order.
    sorts: tuple[tuple[str, str], ...] = ()
    # All must match.
    filters: tuple[PlannedFilter, ...] = ()


@dataclass(frozen=True, slots=True)
class Cover:
    """Page cover (#15): a workspace file, an external https image, or a cover shipped
    with Trameo (`gallery`, #29)."""

    file_id: UUID | None
    name: str | None
    url: str | None
    position: float = DEFAULT_COVER_POSITION
    gallery: str | None = None

    def as_json(self) -> dict[str, Any]:
        if self.file_id is not None:
            return {"fileId": str(self.file_id), "name": self.name or "", "position": self.position}
        if self.gallery is not None:
            return {"gallery": self.gallery, "position": self.position}
        return {"url": self.url, "position": self.position}


def is_cover_url(value: object) -> bool:
    if not isinstance(value, str) or len(value) > MAX_COVER_URL:
        return False
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.netloc)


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


@dataclass(frozen=True, slots=True)
class PlannedRule:
    """A rule of an imported collection (ADR 0020): a view filter on `column`, which is
    "title", "tags" (value: a tag name), "createdAt" (a day) or a page property named
    `column`, of type `property_type`."""

    column: str
    op: str
    value: str | float | None = None
    property_type: str | None = None


@dataclass(slots=True)
class PlannedCollection:
    """A collection (ADR 0020): its rules and its manual list (ids of planned pages)."""

    name: str
    rules: list[PlannedRule] = field(default_factory=list)
    match: str = "all"
    pages: list[UUID] = field(default_factory=list)
