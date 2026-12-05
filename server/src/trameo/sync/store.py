"""Reading and writing Yjs documents in PostgreSQL."""

from dataclasses import dataclass
from typing import Any

from pycrdt import Doc
from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.sync.models import DocSnapshot, DocUpdate

# Ids per statement (PostgreSQL limits bound parameters).
_BATCH = 5000


@dataclass(slots=True)
class LoadedDoc:
    doc: Doc[Any]
    last_update_id: int
    updates_since_snapshot: int


class DocStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def load(self, doc_id: str) -> LoadedDoc:
        """Rebuilds a document: the latest snapshot, then the following updates."""
        doc: Doc[Any] = Doc()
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
                doc.apply_update(snapshot.state)
            rows = await conn.stream(
                select(DocUpdate.id, DocUpdate.data)
                .where(DocUpdate.doc_id == doc_id, DocUpdate.id > after)
                .order_by(DocUpdate.id)
            )
            last = after
            count = 0
            async for row in rows:
                doc.apply_update(row.data)
                last = row.id
                count += 1
        return LoadedDoc(doc=doc, last_update_id=last, updates_since_snapshot=count)

    async def append(self, doc_id: str, data: bytes) -> int:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                insert(DocUpdate).values(doc_id=doc_id, data=data).returning(DocUpdate.id)
            )
            return int(result.scalar_one())

    async def snapshot(self, doc_id: str, upto_update_id: int, state: bytes) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(DocSnapshot).values(
                    doc_id=doc_id, upto_update_id=upto_update_id, state=state
                )
            )

    async def stored_doc_ids(self) -> list[str]:
        """Ids of every document with stored content."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(DocUpdate.doc_id).union(select(DocSnapshot.doc_id)))
            return [row[0] for row in rows]

    async def erase(self, doc_ids: list[str]) -> None:
        """Erases documents for good (their workspace is erased, #42)."""
        async with self._engine.begin() as conn:
            for start in range(0, len(doc_ids), _BATCH):
                batch = doc_ids[start : start + _BATCH]
                await conn.execute(delete(DocUpdate).where(DocUpdate.doc_id.in_(batch)))
                await conn.execute(delete(DocSnapshot).where(DocSnapshot.doc_id.in_(batch)))

    async def count_updates(self, doc_id: str) -> int:
        async with self._engine.connect() as conn:
            result = await conn.execute(
                select(func.count()).select_from(DocUpdate).where(DocUpdate.doc_id == doc_id)
            )
            return int(result.scalar_one())
