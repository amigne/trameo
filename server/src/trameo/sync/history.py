"""Versions of an item (#87, ADR 0035): its stored changes grouped into editing sessions.

A session gathers the changes one person made to an item without a pause of more than
`SESSION_GAP`. Each author keeps their own sessions: when two people write at the same
time, each one's changes stay in a session of their own. Changes whose author is unknown
(stored before authors were recorded, or written by the server) group the same way.

A session is known by the id of its last update: the state of the item "after" it is
every document of the item up to that update.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from trameo.sync.store import StoredChange

SESSION_GAP = timedelta(minutes=10)


@dataclass(slots=True)
class Session:
    author_id: UUID | None
    started_at: datetime
    ended_at: datetime
    changes: list[StoredChange] = field(default_factory=list)
    # Changes an automation made for the author form sessions of their own (ADR 0038).
    automation_id: UUID | None = None

    @property
    def id(self) -> int:
        return self.changes[-1].id

    @property
    def first_id(self) -> int:
        return self.changes[0].id

    def fields(self) -> set[str]:
        """Fields of the item's entry the session changed (title, `prop:<id>`…)."""
        return {name for change in self.changes for name in change.fields}

    def doc_ids(self) -> set[str]:
        return {change.doc_id for change in self.changes}


def sessions_of(changes: Sequence[StoredChange], gap: timedelta = SESSION_GAP) -> list[Session]:
    """Groups the changes (in update order) into sessions, oldest first by their end."""
    open_by_author: dict[tuple[UUID | None, UUID | None], Session] = {}
    found: list[Session] = []
    for change in changes:
        key = (change.author_id, change.automation_id)
        current = open_by_author.get(key)
        if current is None or change.at - current.ended_at > gap:
            current = Session(
                change.author_id, change.at, change.at, automation_id=change.automation_id
            )
            open_by_author[key] = current
            found.append(current)
        current.changes.append(change)
        current.ended_at = max(current.ended_at, change.at)
    found.sort(key=lambda session: session.id)
    return found
