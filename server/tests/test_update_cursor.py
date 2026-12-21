"""Readers of the stored updates never go past one still being written (#550): ids are
taken at insert, so an update may commit before an earlier one."""

from typing import Any

from fastapi import FastAPI
from pycrdt import Doc
from sqlalchemy import insert

from trameo.api import page_watches
from trameo.api.page_triggers import CURSOR, PageTriggers
from trameo.sync.models import DocUpdate

EMPTY = Doc().get_update()


async def test_readers_wait_for_a_late_commit(app: FastAPI) -> None:
    services = app.state.services
    store = services.store
    before = await store.last_id()
    await services.automations.set_cursor(CURSOR, before)
    dispatcher = PageTriggers(services)
    changes: dict[str, Any] = {"created": {}}
    async with services.engine.connect() as late:
        transaction = await late.begin()
        first = (
            await late.execute(
                insert(DocUpdate)
                .values(doc_id="late-first", data=EMPTY, changes=changes)
                .returning(DocUpdate.id)
            )
        ).scalar_one()
        second = await store.append("late-second", EMPTY, changes=changes)
        assert second > first

        upto = await store.settled_upto(before)
        assert upto < first
        assert second not in [u.id for u in await store.changes_since(before, 100, upto)]
        while await dispatcher.dispatch_due():
            pass
        assert await services.automations.cursor(CURSOR, store.last_id) < first

        await transaction.commit()
    assert await store.settled_upto(before) >= second
    read = [u.id for u in await store.changes_since(before, 100, await store.settled_upto(before))]
    assert {first, second} <= set(read)
    while await dispatcher.dispatch_due():
        pass
    assert await services.automations.cursor(CURSOR, store.last_id) >= second


async def test_a_rolled_back_update_is_passed_after_a_while(app: FastAPI) -> None:
    store = app.state.services.store
    before = await store.last_id()
    async with app.state.services.engine.connect() as gone:
        transaction = await gone.begin()
        missing = (
            await gone.execute(
                insert(DocUpdate).values(doc_id="rolled-back", data=EMPTY).returning(DocUpdate.id)
            )
        ).scalar_one()
        await transaction.rollback()
    after = await store.append("after-rollback", EMPTY)

    assert await store.settled_upto(before) == missing - 1
    assert await store.settled_upto(before, grace=0) == after
    # The readers would wait a minute for it: the other tests need not.
    for cursor in (CURSOR, page_watches.CURSOR):
        await app.state.services.automations.set_cursor(cursor, after)
