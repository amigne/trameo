"""Reading and writing Yjs documents in PostgreSQL."""

import asyncio
import re
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from pycrdt import Doc
from sqlalchemy import cast, delete, func, insert, or_, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.sql.elements import ColumnElement

from trameo.core.pairs import Pairs, settled
from trameo.sync.models import DocSnapshot, DocUpdate
from trameo.sync.touched import Touched

# Ids per statement (PostgreSQL limits bound parameters).
_BATCH = 5000
# Size from which a snapshot is looked at in a thread.
_LARGE_STATE = 64 * 1024
# Updates read at a time by `mentioning`.
_SCAN_ROWS = 500
# An id missing below committed ones for this long (seconds) was rolled back (#550): an
# update is inserted alone in its transaction, which never lasts that long.
SETTLE_SECONDS = 60.0
# Ids looked at, at most, by `settled_upto`.
_SETTLE_SCAN = 2000
# An id as text, found where it overlaps another one too (lookahead).
_ID_SHAPED = re.compile(
    rb"(?=([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}))"
)


# Snapshots of a document always kept, the latest ones (#577); older ones: one per day.
KEPT_SNAPSHOTS = 3


@dataclass(frozen=True, slots=True)
class AuthoredChange:
    """An update sent by one account (#174): its document, when, and the entries it
    changed in that document's item map."""

    doc_id: str
    at: datetime
    touched: Touched | None


@dataclass(frozen=True, slots=True)
class StoredChange:
    """An update in the history of an item (#87): of its own document, or of a document
    whose item map holds its entry (`fields`: the fields of the entry it changed)."""

    id: int
    doc_id: str
    author_id: UUID | None
    at: datetime
    fields: tuple[str, ...]
    # The automation that made it for its author (ADR 0044), if any.
    automation_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ChangedUpdate:
    id: int
    doc_id: str
    author_id: UUID | None
    automation_id: UUID | None
    automation_run_id: UUID | None
    changes: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class EditedUpdate:
    id: int
    doc_id: str
    author_id: UUID
    # Entries of the item map it changed (a workspace's pages); None: not tracked.
    touched: dict[str, Any] | None


@dataclass(slots=True)
class LoadedDoc:
    doc: Doc[Any]
    last_update_id: int
    updates_since_snapshot: int
    pairs: Pairs | None = None


class DocStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def load(self, doc_id: str) -> LoadedDoc:
        """Rebuilds a document: the latest snapshot, then the following updates."""
        parts: list[bytes] = []
        async with self._engine.connect() as conn:
            snapshot = (
                await conn.execute(
                    select(DocSnapshot.upto_update_id, DocSnapshot.state)
                    .where(DocSnapshot.doc_id == doc_id)
                    .order_by(DocSnapshot.upto_update_id.desc())
                    .limit(1)
                )
            ).first()
            after = 0
            if snapshot is not None:
                after = snapshot.upto_update_id
                parts.append(snapshot.state)
            rows = await conn.stream(
                select(DocUpdate.id, DocUpdate.data)
                .where(DocUpdate.doc_id == doc_id, DocUpdate.id > after)
                .order_by(DocUpdate.id)
            )
            last = after
            count = 0
            async for row in rows:
                parts.append(row.data)
                last = row.id
                count += 1
        doc, pairs = await _made_of(parts)
        return LoadedDoc(doc=doc, last_update_id=last, updates_since_snapshot=count, pairs=pairs)

    async def append(
        self,
        doc_id: str,
        data: bytes,
        author_id: UUID | None = None,
        touched: Touched | None = None,
        automation_id: UUID | None = None,
        automation_run_id: UUID | None = None,
        changes: dict[str, Any] | None = None,
    ) -> int:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                insert(DocUpdate)
                .values(
                    doc_id=doc_id,
                    data=data,
                    author_id=author_id,
                    touched=touched,
                    automation_id=automation_id,
                    automation_run_id=automation_run_id,
                    changes=changes,
                )
                .returning(DocUpdate.id)
            )
            return int(result.scalar_one())

    async def authored(
        self, author_id: UUID, start: datetime, end: datetime
    ) -> list[AuthoredChange]:
        """The updates one account sent during a period (`end` excluded), in order: the
        activity of a journal day (#174). Updates that changed nothing are left out."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(DocUpdate.doc_id, DocUpdate.created_at, DocUpdate.touched)
                .where(
                    DocUpdate.author_id == author_id,
                    DocUpdate.created_at >= start,
                    DocUpdate.created_at < end,
                    or_(DocUpdate.touched.is_(None), DocUpdate.touched != cast({}, JSONB)),
                )
                .order_by(DocUpdate.id)
            )
            return [
                AuthoredChange(doc_id=row.doc_id, at=row.created_at, touched=row.touched)
                for row in rows
            ]

    async def last_touch(self, doc_id: str, item_id: str) -> int | None:
        """The id of the last update of a document that touched an item's entry: for an
        entry removed for good, its removal."""
        async with self._engine.connect() as conn:
            found = await conn.scalar(
                select(func.max(DocUpdate.id)).where(
                    DocUpdate.doc_id == doc_id, DocUpdate.touched.has_key(item_id)
                )
            )
            return int(found) if found is not None else None

    async def changes_of(self, item_id: str) -> list[StoredChange]:
        """The updates of an item's own document and those that changed its entry in
        another document (the root document of its workspace, its database), in order."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(
                    DocUpdate.id,
                    DocUpdate.doc_id,
                    DocUpdate.author_id,
                    DocUpdate.created_at,
                    DocUpdate.touched[item_id].label("fields"),
                    DocUpdate.automation_id,
                )
                .where(
                    or_(DocUpdate.doc_id == item_id, DocUpdate.touched.has_key(item_id)),
                    # Not the updates that changed nothing (`trameo.sync.touched.NOTHING`).
                    or_(DocUpdate.touched.is_(None), DocUpdate.touched != cast({}, JSONB)),
                )
                .order_by(DocUpdate.id)
            )
            return [
                StoredChange(
                    id=row.id,
                    doc_id=row.doc_id,
                    author_id=row.author_id,
                    at=row.created_at,
                    fields=tuple(row.fields or ()) if row.doc_id != item_id else (),
                    automation_id=row.automation_id,
                )
                for row in rows
            ]

    async def creators(self, doc_id: str, entry_id: str) -> set[UUID | None]:
        """The authors of the updates of a document that created an entry (#374)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(DocUpdate.author_id).where(
                    DocUpdate.doc_id == doc_id,
                    DocUpdate.changes["created"].has_key(entry_id),
                )
            )
            return {row[0] for row in rows}

    async def settled_upto(self, after: int, grace: float = SETTLE_SECONDS) -> int:
        """The last id after `after` up to which every update is known (#550).

        Ids are taken at insert, not at commit: an update may show before an earlier one
        whose transaction is still running. A reader going past a missing id would never
        see it, so this stops before the first one, unless the update after it is older
        than `grace` seconds (the missing one was then rolled back, or erased)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(
                    DocUpdate.id,
                    DocUpdate.created_at < func.now() - func.make_interval(0, 0, 0, 0, 0, 0, grace),
                )
                .where(DocUpdate.id > after)
                .order_by(DocUpdate.id)
                .limit(_SETTLE_SCAN)
            )
            upto = after
            for update_id, old in rows:
                if update_id != upto + 1 and not old:
                    break
                upto = update_id
            return upto

    async def changes_since(
        self, after: int, limit: int = 200, upto: int | None = None
    ) -> list[ChangedUpdate]:
        """Updates after an id (and up to `upto`, if given) that changed properties or
        created entries, in order (the page triggers of automations, #247)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(
                    DocUpdate.id,
                    DocUpdate.doc_id,
                    DocUpdate.author_id,
                    DocUpdate.automation_id,
                    DocUpdate.automation_run_id,
                    DocUpdate.changes,
                    DocUpdate.created_at,
                )
                .where(*_after(after, upto), DocUpdate.changes.is_not(None))
                .order_by(DocUpdate.id)
                .limit(limit)
            )
            return [
                ChangedUpdate(
                    row.id,
                    row.doc_id,
                    row.author_id,
                    row.automation_id,
                    row.automation_run_id,
                    row.changes,
                    row.created_at,
                )
                for row in rows
            ]

    async def edits_since(
        self, after: int, limit: int = 500, upto: int | None = None
    ) -> list[EditedUpdate]:
        """Updates after an id (and up to `upto`, if given) that changed their document,
        with their author, in order (watched pages, #89): those that changed nothing
        (`touched == {}`) are left out."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(DocUpdate.id, DocUpdate.doc_id, DocUpdate.author_id, DocUpdate.touched)
                .where(
                    *_after(after, upto),
                    DocUpdate.author_id.is_not(None),
                    or_(DocUpdate.touched.is_(None), DocUpdate.touched != text("'{}'::jsonb")),
                )
                .order_by(DocUpdate.id)
                .limit(limit)
            )
            return [EditedUpdate(r.id, r.doc_id, r.author_id, r.touched) for r in rows]

    async def last_id(self) -> int:
        async with self._engine.connect() as conn:
            found = (await conn.execute(select(func.max(DocUpdate.id)))).scalar_one()
            return int(found or 0)

    async def replay(self, doc_id: str, upto_update_id: int) -> AsyncIterator[tuple[int, bytes]]:
        """The updates of a document up to an id included, from the start, in order."""
        async with self._engine.connect() as conn:
            rows = await conn.stream(
                select(DocUpdate.id, DocUpdate.data)
                .where(DocUpdate.doc_id == doc_id, DocUpdate.id <= upto_update_id)
                .order_by(DocUpdate.id)
            )
            async for row in rows:
                yield row.id, row.data

    async def state_at(self, doc_id: str, upto_update_id: int) -> Doc[Any]:
        """A document as it was once the update `upto_update_id` was applied: the latest
        snapshot taken before, then the updates up to it (time travel, #87)."""
        parts: list[bytes] = []
        async with self._engine.connect() as conn:
            snapshot = (
                await conn.execute(
                    select(DocSnapshot.upto_update_id, DocSnapshot.state)
                    .where(
                        DocSnapshot.doc_id == doc_id,
                        DocSnapshot.upto_update_id <= upto_update_id,
                    )
                    .order_by(DocSnapshot.upto_update_id.desc())
                    .limit(1)
                )
            ).first()
            after = 0
            if snapshot is not None:
                after = snapshot.upto_update_id
                parts.append(snapshot.state)
            rows = await conn.stream(
                select(DocUpdate.data)
                .where(
                    DocUpdate.doc_id == doc_id,
                    DocUpdate.id > after,
                    DocUpdate.id <= upto_update_id,
                )
                .order_by(DocUpdate.id)
            )
            async for row in rows:
                parts.append(row.data)
        return (await _made_of(parts))[0]

    async def snapshot(self, doc_id: str, upto_update_id: int, state: bytes) -> None:
        """Stores a full state, then drops the snapshots no longer needed (#577): the last
        `KEPT_SNAPSHOTS`, and the last of each day (UTC), stay. A snapshot only shortens the
        rebuilding of a document: the updates are all kept, so `load` and `state_at` give
        the same documents with fewer of them."""
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(DocSnapshot).values(
                    doc_id=doc_id, upto_update_id=upto_update_id, state=state
                )
            )
            of_doc = DocSnapshot.doc_id == doc_id
            latest = (
                select(DocSnapshot.id)
                .where(of_doc)
                .order_by(DocSnapshot.upto_update_id.desc())
                .limit(KEPT_SNAPSHOTS)
            )
            daily = (
                select(func.max(DocSnapshot.upto_update_id))
                .where(of_doc)
                .group_by(func.date_trunc("day", func.timezone("UTC", DocSnapshot.created_at)))
            )
            await conn.execute(
                delete(DocSnapshot).where(
                    of_doc,
                    DocSnapshot.id.not_in(latest.scalar_subquery()),
                    DocSnapshot.upto_update_id.not_in(daily.scalar_subquery()),
                )
            )

    async def stored_doc_ids(self) -> list[str]:
        """Ids of every document with stored content."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(DocUpdate.doc_id).union(select(DocSnapshot.doc_id)))
            return [row[0] for row in rows]

    async def mentioning(self, doc_ids: list[str], needles: list[str]) -> set[str]:
        """Documents among `doc_ids` whose stored updates hold one of `needles` (ids, as
        text): a quick filter before reading them, which may keep a document that no longer
        mentions it. Yjs writes strings as UTF-8, so an id written in a document is found
        as is in one of its updates.

        One pass over the updates whatever the number of needles (#459): the id-shaped
        pieces of each update are looked up in a set, rather than one search per needle."""
        if not doc_ids or not needles:
            return set()
        wanted = {needle.encode() for needle in needles}
        found: set[str] = set()
        async with self._engine.connect() as conn:
            for start in range(0, len(doc_ids), _BATCH):
                batch = doc_ids[start : start + _BATCH]
                result = await conn.stream(
                    select(DocUpdate.doc_id, DocUpdate.data).where(DocUpdate.doc_id.in_(batch))
                )
                async for rows in result.partitions(_SCAN_ROWS):
                    found |= await asyncio.to_thread(_mentions, rows, wanted, frozenset(found))
        return found

    async def erase(self, doc_ids: list[str]) -> None:
        """Erases documents for good (their workspace is erased, #42)."""
        async with self._engine.begin() as conn:
            for start in range(0, len(doc_ids), _BATCH):
                batch = doc_ids[start : start + _BATCH]
                await conn.execute(delete(DocUpdate).where(DocUpdate.doc_id.in_(batch)))
                await conn.execute(delete(DocSnapshot).where(DocSnapshot.doc_id.in_(batch)))


async def _made_of(parts: list[bytes]) -> tuple[Doc[Any], Pairs]:
    """The document made of these updates. They are read in a thread when they are long."""
    if sum(map(len, parts)) < _LARGE_STATE:
        ready, pairs = settled(parts)
    else:
        ready, pairs = await asyncio.to_thread(settled, parts)
    doc: Doc[Any] = Doc()
    for part in ready:
        doc.apply_update(part)
    return doc, pairs


def _after(after: int, upto: int | None) -> list[ColumnElement[bool]]:
    """Ids after `after`, up to `upto` if given."""
    if upto is None:
        return [DocUpdate.id > after]
    return [DocUpdate.id > after, DocUpdate.id <= upto]


def _mentions(rows: Sequence[Any], wanted: set[bytes], known: frozenset[str]) -> set[str]:
    """The documents of `rows` (doc id, update) holding one of `wanted`."""
    # Needles not shaped like an id (none in practice) are searched one by one.
    others = [n for n in wanted if len(n) != 36 or _ID_SHAPED.match(n) is None]
    found: set[str] = set()
    for doc_id, data in rows:
        if doc_id in known or doc_id in found:
            continue
        raw = bytes(data)
        if any(m.group(1) in wanted for m in _ID_SHAPED.finditer(raw)) or any(
            n in raw for n in others
        ):
            found.add(doc_id)
    return found
