"""Page triggers of automations (#247): what an update records, which automations a change
concerns, and the dispatch from the stored updates (restart, loops)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text

from tests.conftest import Account
from trameo.api.page_triggers import CURSOR, PageTriggers
from trameo.automations import Draft
from trameo.automations.catalog import _page_created, _property_changed
from trameo.core.debounce import Debouncer
from trameo.documents.properties import PROPERTIES, root_entry
from trameo.documents.tree import PAGES, read_tree
from trameo.sync.touched import tracking
from trameo.workspaces.service import root_doc_id

STATUS = str(uuid4())
DONE, TODO = str(uuid4()), str(uuid4())


def test_tracking_keeps_values_and_created_entries() -> None:
    doc: Doc[Any] = Doc()
    pages = doc.get(PAGES, type=Map)
    with doc.transaction():
        pages["a"] = Map({"kind": "page", "title": Text("A"), "prop:s": "x"})
    with tracking(doc, PAGES) as tracked:
        with doc.transaction():
            pages["a"]["prop:s"] = "y"
            pages["a"]["icon"] = "★"
        with doc.transaction():
            pages["a"]["prop:s"] = "z"
            pages["b"] = Map({"kind": "page", "parent": "f", "title": Text("B")})
    assert tracked.changes() == {
        "props": {"a": {"prop:s": ["x", "z"]}},
        "created": {"b": {"kind": "page", "parent": "f", "title": "B", "template": None}},
    }
    with tracking(doc, PAGES) as tracked, doc.transaction():
        pages["a"]["icon"] = "☆"
    assert tracked.changes() is None


async def test_settle_waits_for_the_changes_known_so_far_only() -> None:
    done: list[int] = []
    started = asyncio.Event()
    debouncer: Debouncer[str, int]

    async def work(_key: str, value: int) -> None:
        # Changes never stop coming.
        debouncer.put("a", value + 1)
        started.set()
        await asyncio.sleep(0.01)
        done.append(value)

    debouncer = Debouncer(work, 0.01)
    await debouncer.settle("a")  # nothing waits
    debouncer.put("a", 1)
    await started.wait()
    # The work of 1 is under way, 2 already waits: both are done after it.
    await asyncio.wait_for(debouncer.settle("a"), 5)
    assert done == [1, 2]
    assert debouncer.scheduled("a")
    task = debouncer._tasks["a"]
    debouncer._values.clear()
    task.cancel()


def test_trigger_filters() -> None:
    created = {"parent_id": "f", "ancestors": ["f", "top"]}
    assert _page_created({}, created)
    assert _page_created({"folder": "f"}, created)
    assert not _page_created({"folder": "top"}, created)
    assert _page_created({"folder": "top", "subfolders": True}, created)

    change = {"property_id": "p", "property": "Status", "before": "Todo", "after": "Done"}
    assert _property_changed({"property": "status"}, change)
    assert _property_changed({"property": "p", "to": "done"}, change)
    assert not _property_changed({"property": "p", "to": "Todo"}, change)
    assert not _property_changed({"property": "Owner"}, change)
    assert _property_changed({"property": "p", "from": "todo", "to": "DONE"}, change)
    assert _property_changed({"property": "p", "to": "a"}, {**change, "after": ["a", "b"]})


pytestmark = pytest.mark.db


async def _change(services: Any, doc_id: str, change: Any) -> None:
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    before = doc.get_state()
    with doc.transaction():
        change(doc)
    await services.hub.apply_server_update(doc_id, doc.get_update(before), None)


async def test_page_triggers_dispatch(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    services = app.state.services
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Flow"})
    workspace_id = UUID(made.json()["id"])
    root_id = root_doc_id(workspace_id)
    folder, other = uuid4(), uuid4()

    def setup(doc: Doc[Any]) -> None:
        pages = doc.get(PAGES, type=Map)
        for index, page_id in enumerate((folder, other)):
            pages[str(page_id)] = Map(
                {
                    "kind": "folder",
                    "parent": None,
                    "order": f"a{index}",
                    "title": Text("Inbox" if page_id == folder else "Other"),
                    "trashedAt": None,
                }
            )
        doc.get(PROPERTIES, type=Map)[STATUS] = Map(
            {
                "name": "Status",
                "type": "select",
                "order": "a0",
                "options": Map(
                    {
                        TODO: Map({"name": "Todo", "order": "a0"}),
                        DONE: Map({"name": "Done", "order": "a1"}),
                    }
                ),
            }
        )

    await _change(services, root_id, setup)
    await services.projector.flush()
    dispatcher = PageTriggers(services)
    # Past what the earlier tests left, gaps in the ids included.
    await services.automations.set_cursor(CURSOR, await services.store.last_id())

    admin_id = UUID(admin.user_id)
    in_inbox = await services.automations.create(
        workspace_id,
        admin_id,
        Draft(
            name="Tag the inbox",
            trigger={"type": "core.page_created", "config": {"folder": str(folder)}},
            steps=[
                {
                    "id": "tag",
                    "type": "action",
                    "action": "core.change_tags",
                    "config": {"add": "new"},
                }
            ],
        ),
    )
    # Sets the property it watches: it must not start itself again.
    on_done = await services.automations.create(
        workspace_id,
        admin_id,
        Draft(
            name="Reopen",
            trigger={
                "type": "core.property_changed",
                "config": {"property": "Status", "to": "Done"},
            },
            steps=[
                {
                    "id": "reopen",
                    "type": "action",
                    "action": "core.set_properties",
                    "config": {"values": {"Status": "Todo"}},
                }
            ],
        ),
    )
    page, elsewhere = uuid4(), uuid4()

    def create(doc: Doc[Any]) -> None:
        pages = doc.get(PAGES, type=Map)
        for page_id, parent in ((page, folder), (elsewhere, other)):
            pages[str(page_id)] = Map(
                {
                    "kind": "page",
                    "parent": str(parent),
                    "order": "a0",
                    "title": Text("Note"),
                    "trashedAt": None,
                }
            )

    await _change(services, root_id, create)
    # Read at once: the automation must not start before its page is known (#958).
    assert await dispatcher.dispatch_due() >= 1
    assert await services.documents.get_page(page) is not None
    runs = await services.automations.runs(in_inbox.id)
    assert len(runs) == 1
    assert runs[0].triggered_by is None or runs[0].triggered_by == admin_id

    def set_status(value: str) -> Any:
        def change(doc: Doc[Any]) -> None:
            doc.get(PAGES, type=Map)[str(page)][f"prop:{STATUS}"] = value

        return change

    await _change(services, root_id, set_status(TODO))  # not "Done": nothing starts
    await _change(services, root_id, set_status(DONE))
    while await dispatcher.dispatch_due():
        pass
    await services.automations.run_due()
    assert [r.state for r in await services.automations.runs(on_done.id)] == ["succeeded"]
    # Its own change (back to "Todo") is dispatched, without starting it again.
    while await dispatcher.dispatch_due():
        pass
    assert len(await services.automations.runs(on_done.id)) == 1
    root = await services.load_doc(root_id)
    entry = root_entry(root, page)
    assert entry is not None
    assert entry[f"prop:{STATUS}"] == TODO
    assert any(n.id == page and n.tag_ids for n in read_tree(root))

    # Only the updates that changed properties or created entries are read.
    assert all(isinstance(u.changes, dict) for u in await services.store.changes_since(0, 10_000))

    # A restart that dispatches the same changes again starts nothing more.
    await services.automations.set_cursor(CURSOR, 0)
    while await dispatcher.dispatch_due():
        pass
    assert len(await services.automations.runs(in_inbox.id)) == 1
    assert len(await services.automations.runs(on_done.id)) == 1


async def test_a_batch_waits_once_for_the_tree(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every update of a batch was stored before it is read: one wait covers them all, even
    while someone keeps editing the tree (#999)."""
    services = app.state.services
    workspace = await services.workspaces.create("Batch")
    root_id = root_doc_id(workspace.id)
    dispatcher = PageTriggers(services)
    # Past what the earlier tests left, gaps in the ids included.
    await services.automations.set_cursor(CURSOR, await services.store.last_id())
    empty = Doc[Any]().get_update()
    for _ in range(3):
        await services.store.append(root_id, empty, changes={"created": {}})
    settled: list[Any] = []

    async def settle(workspace_id: Any) -> None:
        settled.append(workspace_id)

    monkeypatch.setattr(services.projector, "settle", settle)
    while await dispatcher.dispatch_due():
        pass
    assert settled == [workspace.id]
