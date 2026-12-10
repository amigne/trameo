"""Items an update touches in a document's item map (page history, #87).

The root document of a workspace keeps, for each item, its title, icon, properties and
tags in its `pages` map; the document of a database keeps the values of its rows in the
same kind of map. An update that changes one of these entries belongs to the history of
that item: the store records, with the update, which entries it changed and which fields.

`*` stands for the whole entry (created, removed or replaced). An update that changes
nothing at all (a device sending again what the server already has, as when it reconnects)
is recorded as `{}` (`NOTHING`): it stays stored, but belongs to nobody's history.
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

from pycrdt import Doc, Map, Text

WHOLE = "*"
PROP_PREFIX = "prop:"
# Fields of a new entry kept for the page triggers (#247).
CREATED_FIELDS = ("kind", "parent", "title", "template")

Touched = dict[str, list[str]]

# Recorded for an update that changed nothing in the document.
NOTHING: Touched = {}


def collect(events: Iterable[Any], into: dict[str, set[str]]) -> None:
    """Adds the entries and fields of deep events on the item map to `into`."""
    for event in events:
        path = list(getattr(event, "path", ()))
        if not path:
            # The map itself: entries added, removed or replaced.
            for key in getattr(event, "keys", {}) or {}:
                into.setdefault(str(key), set()).add(WHOLE)
            continue
        entry = str(path[0])
        if len(path) == 1:
            # A field of the entry set or removed.
            fields = into.setdefault(entry, set())
            for key in getattr(event, "keys", {}) or {}:
                fields.add(str(key))
        else:
            # Inside a field (the text of a title, a nested value).
            into.setdefault(entry, set()).add(str(path[1]))


def as_record(found: dict[str, set[str]], changed: bool = True) -> Touched | None:
    """The form stored with an update: entry -> sorted fields; None if no entry changed,
    `NOTHING` if the document did not change at all."""
    if not changed:
        return NOTHING
    if not found:
        return None
    return {entry: sorted(fields) for entry, fields in sorted(found.items())}


def plain(value: Any) -> Any:
    """A JSON form of a stored value (text, nested maps)."""
    if isinstance(value, Text):
        return str(value)
    if isinstance(value, Map):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def collect_values(events: Iterable[Any], into: dict[str, Any]) -> None:
    """Values before and after of the properties an update changed, and the entries it
    created, for the page triggers of automations (#247, ADR 0038)."""
    for event in events:
        path = list(getattr(event, "path", ()))
        keys = getattr(event, "keys", {}) or {}
        if not path:
            for key, change in keys.items():
                if change.get("action") == "add" and isinstance(change.get("newValue"), Map):
                    entry = change["newValue"]
                    into.setdefault("created", {})[str(key)] = {
                        name: plain(entry.get(name)) for name in CREATED_FIELDS
                    }
            continue
        if len(path) != 1:
            continue
        entry_id = str(path[0])
        for key, change in keys.items():
            if not str(key).startswith(PROP_PREFIX):
                continue
            values = into.setdefault("props", {}).setdefault(entry_id, {})
            before = values[str(key)][0] if str(key) in values else plain(change.get("oldValue"))
            values[str(key)] = [before, plain(change.get("newValue"))]


class Tracked:
    """What the transactions applied inside a `tracking` block did."""

    def __init__(self) -> None:
        self.found: dict[str, set[str]] = {}
        self.values: dict[str, Any] = {}
        self.changed = False

    def observe(self, events: Iterable[Any]) -> None:
        events = list(events)
        collect(events, self.found)
        collect_values(events, self.values)

    def record(self) -> Touched | None:
        return as_record(self.found, self.changed)

    def changes(self) -> dict[str, Any] | None:
        """Properties changed (before, after) and entries created; None if neither."""
        props = {
            entry: {k: v for k, v in fields.items() if v[0] != v[1]}
            for entry, fields in self.values.get("props", {}).items()
        }
        props = {entry: fields for entry, fields in props.items() if fields}
        created = self.values.get("created", {})
        if not props and not created:
            return None
        return {"props": props, "created": created}


@contextmanager
def tracking(doc: Doc[Any], map_name: str | None) -> Iterator[Tracked]:
    """Collects what the transactions applied inside the block change: in the item map
    (none for a document without one), and whether they changed the document at all."""
    tracked = Tracked()

    def changed(_event: Any) -> None:
        tracked.changed = True

    # pycrdt calls a document observer only for a transaction that changed something.
    doc_subscription = doc.observe(changed)
    items = doc.get(map_name, type=Map) if map_name is not None else None
    subscription = items.observe_deep(tracked.observe) if items is not None else None
    try:
        yield tracked
    finally:
        doc.unobserve(doc_subscription)
        if items is not None and subscription is not None:
            items.unobserve(subscription)
