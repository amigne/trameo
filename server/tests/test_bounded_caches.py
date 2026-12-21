"""Caches and snapshots bounded (#577)."""

from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from pycrdt import Doc, Text
from sqlalchemy import func, select, update

from tests.test_extensions import build
from trameo.core.lru import Lru
from trameo.plugins import service as plugins
from trameo.sync import store as store_module
from trameo.sync.models import DocSnapshot


def test_the_least_recently_used_go_first() -> None:
    cache: Lru[str, int] = Lru(2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1  # "b" is now the oldest
    cache.put("c", 3)
    assert "b" not in cache
    assert (cache.get("a"), cache.get("c"), len(cache)) == (1, 3, 2)


def test_a_weighted_cache_keeps_its_total_under_the_limit() -> None:
    cache: Lru[str, bytes] = Lru(10, weight=len)
    cache.put("a", b"1234")
    cache.put("b", b"1234")
    cache.put("c", b"1234")
    assert "a" not in cache
    assert cache.total == 8
    cache.put("big", b"x" * 11)  # heavier than the limit: not kept, the others stay
    assert "big" not in cache
    assert len(cache) == 2
    cache.put("b", b"12")  # a value replaced counts once
    assert cache.total == 6
    assert cache.pop("b") == b"12"
    assert cache.total == 4


def test_client_files_are_bounded_by_size(tmp_path: Path) -> None:
    package = build(tmp_path, files={"dist/big.css": b"x" * 600})
    kept: Lru[Any, Any] = Lru(1000, weight=lambda file: len(file.body))
    with patch.object(plugins, "_client_files", kept):
        first = plugins._client_file(package, "a" * 64, "dist/big.css")
        assert plugins._client_file(package, "a" * 64, "dist/big.css") is first
        assert kept.total == 600
        plugins._client_file(package, "a" * 64, "dist/demo.css")
        plugins._client_file(package, "b" * 64, "dist/big.css")  # a new checksum
        assert kept.total <= 1000
        assert (package, "a" * 64, "dist/big.css") not in kept


@pytest.mark.db
async def test_snapshots_are_pruned_and_history_kept(app: FastAPI) -> None:
    store = app.state.services.store
    doc_id = str(uuid4())
    doc: Doc[Any] = Doc()
    body = doc.get("t", type=Text)
    points: list[tuple[int, str]] = []
    for day in range(6):
        for _ in range(2):
            before = doc.get_state()
            body += f"[{len(points)}]"
            last = await store.append(doc_id, doc.get_update(before))
            points.append((last, str(body)))
            await store.snapshot(doc_id, last, doc.get_update())
            # Taken `day` days ago, the earlier ones first.
            async with store._engine.begin() as conn:
                await conn.execute(
                    update(DocSnapshot)
                    .where(DocSnapshot.doc_id == doc_id, DocSnapshot.upto_update_id == last)
                    .values(created_at=func.now() - func.make_interval(0, 0, 0, 6 - day))
                )
    async with store._engine.connect() as conn:
        kept = (
            (
                await conn.execute(
                    select(DocSnapshot.upto_update_id)
                    .where(DocSnapshot.doc_id == doc_id)
                    .order_by(DocSnapshot.upto_update_id)
                )
            )
            .scalars()
            .all()
        )
    ids = [point for point, _ in points]
    # The last of each day, and the three latest.
    assert kept == [ids[1], ids[3], ids[5], ids[7], ids[9], ids[10], ids[11]]
    assert store_module.KEPT_SNAPSHOTS == 3
    for point, text in points:
        assert str((await store.state_at(doc_id, point)).get("t", type=Text)) == text
    assert str((await store.load(doc_id)).doc.get("t", type=Text)) == points[-1][1]
