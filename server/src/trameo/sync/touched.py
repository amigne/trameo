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

from pycrdt import Doc, Map

WHOLE = "*"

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


class Tracked:
    """What the transactions applied inside a `tracking` block did."""

    def __init__(self) -> None:
        self.found: dict[str, set[str]] = {}
        self.changed = False

    def record(self) -> Touched | None:
        return as_record(self.found, self.changed)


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
    subscription = (
        items.observe_deep(lambda events: collect(events, tracked.found))
        if items is not None
        else None
    )
    try:
        yield tracked
    finally:
        doc.unobserve(doc_subscription)
        if items is not None and subscription is not None:
            items.unobserve(subscription)
