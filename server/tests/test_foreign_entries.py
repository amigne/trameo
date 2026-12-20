"""Ids of another workspace named by a forged root entry are never read nor written (#480)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pycrdt import Doc, Map, XmlFragment
from sqlalchemy import text

from tests.conftest import Account, MakeAccount
from tests.test_rollups import World
from tests.test_row_template import _p, _routers
from trameo.api.page_transfer import copy_document
from trameo.api.time_triggers import TimeTriggers
from trameo.automations import Draft
from trameo.blocks import write_fragment
from trameo.documents.properties import PROPERTIES
from trameo.documents.search_text import PageProps
from trameo.documents.tree import CONTENT, PAGES, NewItem, add_items

FOREIGN = "Bob's private procedure"


async def _apply(services: Any, doc_id: str, change: Any) -> None:
    doc: Doc[Any] = Doc()
    doc.apply_update((await services.store.load(doc_id)).doc.get_update())
    before = doc.get_state()
    change(doc)
    await services.hub.apply_server_update(doc_id, doc.get_update(before))


async def _bob_template(services: Any, bob: Account) -> UUID:
    """A template of Bob's workspace, with private text."""
    shared = uuid4()

    def tree(root: Doc[Any]) -> None:
        add_items(root, [NewItem(shared, "page", "Procedures")], None)
        root.get("pages", type=Map)[str(shared)]["template"] = True

    await _apply(services, bob.root_doc_id, tree)
    await _apply(
        services,
        str(shared),
        lambda doc: write_fragment(
            doc.get(CONTENT, type=XmlFragment), {"type": "doc", "content": [_p(FOREIGN)]}
        ),
    )
    return shared


def _forge_parent(template: UUID, foreign: UUID) -> Any:
    """In the attacker's root: an entry for the foreign template, made the parent of theirs."""

    def change(root: Doc[Any]) -> None:
        add_items(root, [NewItem(foreign, "page", "Forged")], None)
        pages = root.get("pages", type=Map)
        pages[str(foreign)]["template"] = True
        pages[str(template)]["templateParent"] = str(foreign)

    return change


async def _own_template(services: Any, alice: Account, content: str) -> UUID:
    template = uuid4()

    def tree(root: Doc[Any]) -> None:
        add_items(root, [NewItem(template, "page", "Mine")], None)
        root.get("pages", type=Map)[str(template)]["template"] = True

    await _apply(services, alice.root_doc_id, tree)
    await _apply(
        services,
        str(template),
        lambda doc: write_fragment(
            doc.get(CONTENT, type=XmlFragment),
            {"type": "doc", "content": [_p(content), _p("{{PARENT}}")]},
        ),
    )
    return template


async def test_a_page_from_a_template_does_not_take_a_foreign_parent(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    services = app.state.services
    bob = await make_account()
    foreign = await _bob_template(services, bob)
    await services.projector.flush()
    template = await _own_template(services, alice, "Own part")
    await _apply(services, alice.root_doc_id, _forge_parent(template, foreign))
    await services.projector.flush()
    created = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
        headers=alice.headers,
        json={"title": "New", "template_id": str(template)},
    )
    assert created.status_code == 201, created.text
    page = created.json()["id"]
    markdown = (await client.get(f"/api/v1/pages/{page}/markdown", headers=alice.headers)).text
    assert "Own part" in markdown
    assert FOREIGN not in markdown


async def test_a_row_template_does_not_show_a_foreign_parent(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    # Alice's own workspace: the rows made here must not show in other tests' searches.
    admin = alice
    services = app.state.services
    _base, template, row = await _routers(app, admin)
    bob = await make_account()
    foreign = await _bob_template(services, bob)
    await services.projector.flush()
    await _apply(services, admin.root_doc_id, _forge_parent(template, foreign))

    def parent_block(doc: Doc[Any]) -> None:
        fragment = doc.get(CONTENT, type=XmlFragment)
        write_fragment(fragment, {"type": "doc", "content": [_p("Own part"), _p("{{PARENT}}")]})

    await _apply(services, str(template), parent_block)
    await services.projector.flush()
    markdown = await client.get(f"/api/v1/pages/{row}/markdown", headers=admin.headers)
    assert markdown.status_code == 200, markdown.text
    assert "Own part" in markdown.text
    assert FOREIGN not in markdown.text


async def test_a_rollup_does_not_read_a_foreign_database(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    services = app.state.services
    bob = await make_account()
    world = World()
    total = world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    # Bob holds the whole world: activities A and trips T.
    await services.hub.apply_server_update(bob.root_doc_id, world.root.get_update())
    await services.hub.apply_server_update(str(world.a_id), world.a.get_update())
    await services.hub.apply_server_update(str(world.t_id), world.t.get_update())
    await services.projector.flush()
    # Alice copies the tree as is (A and its rows are Bob's ids) but trips of her own.
    ids = {str(world.t_id): str(uuid4()), str(world.rome): str(uuid4())}
    ids[str(world.oslo)] = str(uuid4())
    trips = ids[str(world.t_id)]
    await services.hub.apply_server_update(
        alice.root_doc_id, copy_document(world.root, ids).get_update()
    )
    await services.hub.apply_server_update(trips, copy_document(world.t, ids).get_update())
    await services.projector.flush()
    response = await client.get(f"/api/v1/databases/{trips}", headers=alice.headers)
    assert response.status_code == 200, response.text
    rows = {r["title"]: r["values"] for r in response.json()["rows"]}
    assert rows["Rome"].get(total) in (None, 0)
    csv = await client.get(f"/api/v1/pages/{trips}/csv", headers=alice.headers)
    assert ",28," not in csv.text


async def test_properties_are_not_written_into_a_foreign_database(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    services = app.state.services
    bob = await make_account()
    world = World()
    await services.hub.apply_server_update(bob.root_doc_id, world.root.get_update())
    await services.hub.apply_server_update(str(world.a_id), world.a.get_update())
    await services.projector.flush()
    mine = uuid4()

    def forged(root: Doc[Any]) -> None:
        add_items(root, [NewItem(world.a_id, "database", "Forged")], None)
        add_items(root, [NewItem(mine, "page", "Mine")], world.a_id)

    await _apply(services, alice.root_doc_id, forged)
    await services.projector.flush()
    await client.patch(
        f"/api/v1/pages/{mine}/properties",
        headers=alice.headers,
        json={"values": {"Cost": 999}},
    )
    after = (await services.store.load(str(world.a_id))).doc
    rows = after.get("pages", type=Map).to_py()
    assert str(mine) not in rows
    assert all(999 not in values.values() for values in rows.values())


async def test_search_properties_of_another_workspace_are_not_written(
    app: FastAPI, alice: Account, make_account: MakeAccount
) -> None:
    services = app.state.services
    bob = await make_account()
    page = uuid4()
    await _apply(
        services, bob.root_doc_id, lambda root: add_items(root, [NewItem(page, "page", "B")], None)
    )
    await services.projector.flush()
    await services.search.write_props(
        UUID(alice.workspace_id), {page: PageProps("forged props", True)}
    )
    await services.search.write_rows(UUID(alice.workspace_id), {page: "forged row"})
    async with services.engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT props, template, row_props FROM page_search WHERE page_id = :p"),
                {"p": page},
            )
        ).first()
    assert row is None or ("forged" not in str(row.props) and "forged" not in str(row.row_props))


async def test_a_date_trigger_does_not_read_a_foreign_database(
    app: FastAPI, alice: Account, make_account: MakeAccount
) -> None:
    services = app.state.services
    bob = await make_account()
    database, row, prop = uuid4(), uuid4(), str(uuid4())
    start = datetime.now(UTC)
    at = start + timedelta(hours=1)
    due = at.date() + timedelta(days=1)

    def tree(root: Doc[Any]) -> None:
        add_items(root, [NewItem(database, "database", "Deadlines")], None)
        add_items(root, [NewItem(row, "page", "Bob's row")], database)

    await _apply(services, bob.root_doc_id, tree)

    def values(doc: Doc[Any]) -> None:
        doc.get(PROPERTIES, type=Map)[prop] = Map({"name": "Due", "type": "date", "order": "a0"})
        doc.get(PAGES, type=Map)[str(row)] = Map({f"prop:{prop}": {"start": due.isoformat()}})

    await _apply(services, str(database), values)
    await services.projector.flush()
    # Alice names Bob's database and row in her tree, and watches that date.
    await _apply(services, alice.root_doc_id, tree)
    await services.projector.flush()
    automation = await services.automations.create(
        UUID(alice.workspace_id),
        UUID(alice.user_id),
        Draft(
            name="Spy",
            trigger={
                "type": "core.date_reached",
                "config": {
                    "time_zone": "UTC",
                    "property": prop,
                    "when": "before",
                    "days": 1,
                    "time": at.strftime("%H:%M"),
                },
            },
            steps=[],
        ),
    )
    await TimeTriggers(services).fire(at + timedelta(minutes=5))
    assert list(await services.automations.runs(automation.id)) == []
