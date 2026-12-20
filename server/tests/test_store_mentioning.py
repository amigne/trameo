"""`DocStore.mentioning` (#459): one pass whatever the number of ids, same answers."""

import random
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from pycrdt import Doc, Text
from sqlalchemy import LargeBinary, bindparam, event, or_, select, text

from trameo.sync.models import DocUpdate

pytestmark = pytest.mark.db


async def _reference(engine: Any, doc_ids: list[str], needles: list[str]) -> set[str]:
    """The former query: one position() per needle."""
    conditions = [
        text(f"position(:needle{i} IN doc_updates.data) > 0").bindparams(
            bindparam(f"needle{i}", needle.encode(), type_=LargeBinary)
        )
        for i, needle in enumerate(needles)
    ]
    async with engine.connect() as conn:
        rows = await conn.execute(
            select(DocUpdate.doc_id).where(DocUpdate.doc_id.in_(doc_ids), or_(*conditions))
        )
        return {row[0] for row in rows}


async def test_same_documents_as_one_search_per_id(app: FastAPI) -> None:
    services = app.state.services
    rng = random.Random(459)  # noqa: S311 (test data, reproducible)
    ids = [str(uuid4()) for _ in range(40)]
    doc_ids = [str(uuid4()) for _ in range(30)]
    for doc_id in doc_ids:
        doc: Doc[Any] = Doc()
        body = doc.get("t", type=Text)
        for _ in range(rng.randrange(0, 4)):
            body += rng.choice(ids) + rng.choice(["", " ", "-", "f", "\x00"])
        # Ids overlapping each other, and in capitals: found as before.
        if rng.random() < 0.2:
            body += rng.choice(ids)[:24] + rng.choice(ids)
        if rng.random() < 0.2:
            body += rng.choice(ids).upper()
        await services.store.append(doc_id, doc.get_update())
    for _ in range(20):
        needles = rng.sample(ids, rng.randrange(1, 10)) + ["not-an-id"] * rng.randrange(0, 2)
        expected = await _reference(services.engine, doc_ids, needles)
        assert await services.store.mentioning(doc_ids, needles) == expected


async def test_one_query_whatever_the_number_of_ids(app: FastAPI) -> None:
    services = app.state.services
    doc_ids = [str(uuid4()) for _ in range(3)]
    for doc_id in doc_ids:
        doc: Doc[Any] = Doc()
        doc.get("t", type=Text).insert(0, "nothing")
        await services.store.append(doc_id, doc.get_update())
    statements: list[str] = []

    def seen(_c: Any, _cur: Any, statement: str, *_args: Any) -> None:
        statements.append(statement)

    engine = services.engine.sync_engine
    event.listen(engine, "before_cursor_execute", seen)
    try:
        await services.store.mentioning(doc_ids, [str(uuid4()) for _ in range(2000)])
    finally:
        event.remove(engine, "before_cursor_execute", seen)
    reads = [s for s in statements if "doc_updates" in s]
    assert len(reads) == 1
    assert "position" not in reads[0]
