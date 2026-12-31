"""Moving and copying pages to another workspace (#414)."""

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest
from pycrdt import Doc, Map, Text, XmlElement, XmlFragment, XmlText

from tests.conftest import Account
from tests.test_automation_actions import _apply
from tests.test_files import _upload
from trameo.api.page_transfer import (
    TransferError,
    _RootWriter,
    check_destination,
    clear_source,
    copy_document,
    keep_rows,
    select_items,
    transfer,
    write_entries,
)
from trameo.api.page_triggers import PageTriggers
from trameo.automations import Draft
from trameo.documents.properties import PROPERTIES
from trameo.documents.tree import PAGES, SYNCED, TAGS, read_tree
from trameo.workspaces.service import root_doc_id

ALICE = UUID("00000000-0000-4000-8000-00000000000a")


def _id() -> str:
    return str(uuid.uuid4())


def _page(root: Doc[Any], page_id: str, parent: str | None, title: str, **fields: Any) -> None:
    root.get(PAGES, type=Map)[page_id] = Map(
        {"title": Text(title), "parent": parent, "order": "a0", "createdAt": 1.0} | fields
    )


def _content(doc: Doc[Any], text: str, **link: Any) -> XmlText:
    fragment = doc.get("content", type=XmlFragment)
    paragraph = fragment.children.append(XmlElement("paragraph"))
    run = paragraph.children.append(XmlText())
    run.insert(0, text, {"link": link} if link else None)
    return run


# ------------------------------------------------------------------------- selection


def test_selection_takes_subpages_but_not_the_trash() -> None:
    root: Doc[Any] = Doc()
    a, b, c, d = _id(), _id(), _id(), _id()
    _page(root, a, None, "A")
    _page(root, b, a, "B")
    _page(root, c, b, "C")
    _page(root, d, a, "D", trashedAt=5.0)
    selection = select_items(read_tree(root), [UUID(b), UUID(a)])
    assert [str(i) for i in selection.ids] == [a, b, c]
    assert selection.tops == [UUID(a)]
    with pytest.raises(TransferError):
        select_items(read_tree(root), [UUID(d)])
    with pytest.raises(TransferError):
        select_items(read_tree(root), [uuid.uuid4()])


def test_rows_chosen_without_their_database() -> None:
    root: Doc[Any] = Doc()
    db, row = _id(), _id()
    _page(root, db, None, "Tasks", kind="database")
    _page(root, row, db, "Row")
    selection = select_items(read_tree(root), [UUID(row)])
    assert selection.rows_alone == {UUID(row): UUID(db)}
    assert select_items(read_tree(root), [UUID(db)]).rows_alone == {}


def test_keep_rows_strips_the_rows_left_out() -> None:
    """#562: a database copied with part of its rows keeps only their values."""
    database: Doc[Any] = Doc()
    kept, left = _id(), _id()
    rows = database.get(PAGES, type=Map)
    rows[kept] = Map({"status": "done"})
    rows[left] = Map({"status": "secret"})
    database.get(PROPERTIES, type=Map)["status"] = Map({"name": "Status", "type": "text"})
    keep_rows(database, {kept})
    assert set(database.get(PAGES, type=Map).keys()) == {kept}
    assert "status" in database.get(PROPERTIES, type=Map)
    keep_rows(database, set())
    assert len(database.get(PAGES, type=Map)) == 0


def test_destination_is_a_page_or_a_folder() -> None:
    root: Doc[Any] = Doc()
    folder, db, gone = _id(), _id(), _id()
    _page(root, folder, None, "Folder", kind="folder")
    _page(root, db, None, "Tasks", kind="database")
    _page(root, gone, None, "Old", trashedAt=1.0)
    nodes = read_tree(root)
    check_destination(nodes, None)
    check_destination(nodes, UUID(folder))
    for refused in (db, gone, _id()):
        with pytest.raises(TransferError):
            check_destination(nodes, UUID(refused))


# ------------------------------------------------------------------------- documents


def test_copied_document_keeps_its_items() -> None:
    source: Doc[Any] = Doc()
    old, new = _id(), _id()
    run = _content(source, "see this", pageId=old, href=f"/p/{old}")
    run.insert(0, "Hello ")
    copy = copy_document(source, {old: new})
    paragraph = copy.get("content", type=XmlFragment).children[0]
    assert isinstance(paragraph, XmlElement)
    chunks = paragraph.children[0].diff()  # type: ignore[union-attr]
    assert chunks[0] == ("Hello ", None)
    assert chunks[1][1] == {"link": {"pageId": new, "href": f"/p/{new}"}}
    # Same items: the source's update brings nothing new (no text written twice).
    before = str(copy.get("content", type=XmlFragment))
    copy.apply_update(source.get_update())
    assert str(copy.get("content", type=XmlFragment)) == before


# ---------------------------------------------------------------------- root entries


def test_entries_match_tags_and_properties_by_name() -> None:
    source: Doc[Any] = Doc()
    dest: Doc[Any] = Doc()
    page, sub = _id(), _id()
    tag_src, tag_dst, tag_new = _id(), _id(), _id()
    status_src, status_dst, notes = _id(), _id(), _id()
    source.get(TAGS, type=Map).update(
        {
            tag_src: Map({"name": "Urgent", "color": "red"}),
            tag_new: Map({"name": "Idea", "color": "blue"}),
        }
    )
    dest.get(TAGS, type=Map)[tag_dst] = Map({"name": "urgent", "color": "gray"})
    source.get(PROPERTIES, type=Map).update(
        {
            status_src: Map(
                {
                    "name": "Status",
                    "type": "select",
                    "order": "a0",
                    "options": Map({"o1": Map({"name": "Done", "color": "green"})}),
                }
            ),
            notes: Map({"name": "Notes", "type": "text", "order": "a1"}),
        }
    )
    dest.get(PROPERTIES, type=Map)[status_dst] = Map(
        {
            "name": "status",
            "type": "select",
            "order": "a0",
            "options": Map({"x9": Map({"name": "done", "color": "gray"})}),
        }
    )
    _page(
        source,
        page,
        None,
        "Plan",
        **{
            f"tag:{tag_src}": True,
            f"tag:{tag_new}": True,
            f"prop:{status_src}": "o1",
            f"prop:{notes}": "keep",
            "reviewAt": "2027-01-01",
            "journal": "2026-12-01",
        },
    )
    _page(source, sub, page, "Sub")
    selection = select_items(read_tree(source), [UUID(page)])
    ids = {page: _id(), sub: _id()}
    update = write_entries(source, dest, selection, ids, None, ALICE, "move", now_ms=42.0)
    assert update is not None
    entries = dest.get(PAGES, type=Map)
    copy = entries[ids[page]]
    assert str(copy["title"]) == "Plan"
    assert copy[f"tag:{tag_dst}"] is True
    assert copy[f"tag:{tag_new}"] is True
    assert dest.get(TAGS, type=Map)[tag_new]["name"] == "Idea"
    assert copy[f"prop:{status_dst}"] == "x9"
    assert copy[f"prop:{notes}"] == "keep"
    assert dest.get(PROPERTIES, type=Map)[notes]["name"] == "Notes"
    assert copy["reviewAt"] == "2027-01-01"
    assert "journal" not in copy
    assert copy["createdAt"] == 42.0
    assert copy["createdBy"] == str(ALICE)
    assert copy["parent"] is None
    assert entries[ids[sub]]["parent"] == ids[page]

    # A copy leaves the review date to the original.
    dest2: Doc[Any] = Doc()
    write_entries(source, dest2, selection, ids, None, ALICE, "copy")
    assert "reviewAt" not in dest2.get(PAGES, type=Map)[ids[page]]


def test_row_values_become_properties() -> None:
    source: Doc[Any] = Doc()
    dest: Doc[Any] = Doc()
    db_doc: Doc[Any] = Doc()
    db, row, column = _id(), _id(), _id()
    _page(source, db, None, "Tasks", kind="database")
    _page(source, row, db, "Row")
    db_doc.get(PROPERTIES, type=Map)[column] = Map({"name": "Hours", "type": "number"})
    db_doc.get(PAGES, type=Map)[row] = Map({f"prop:{column}": 3.0})
    selection = select_items(read_tree(source), [UUID(row)])
    ids = {row: _id()}
    columns = {k: v for k, v in db_doc.get(PROPERTIES, type=Map).items()}
    write_entries(
        source,
        dest,
        selection,
        ids,
        None,
        ALICE,
        "move",
        row_values={UUID(row): (columns, db_doc.get(PAGES, type=Map)[row])},
    )
    assert dest.get(PAGES, type=Map)[ids[row]][f"prop:{column}"] == 3.0
    assert dest.get(PROPERTIES, type=Map)[column]["type"] == "number"


def test_the_order_of_the_properties_goes_along() -> None:
    """#396: with the ids the properties have in the destination."""
    source: Doc[Any] = Doc()
    dest: Doc[Any] = Doc()
    db_doc: Doc[Any] = Doc()
    page, plain, db, row = (_id() for _ in range(4))
    hours, status, there, column, gone = (_id() for _ in range(5))
    for prop, name in ((hours, "Hours"), (status, "Status")):
        source.get(PROPERTIES, type=Map)[prop] = Map({"name": name, "type": "text"})
    # Another property of the same name and type in the destination.
    dest.get(PROPERTIES, type=Map)[there] = Map({"name": "hours", "type": "text", "order": "a0"})
    values = {f"prop:{hours}": "3", f"prop:{status}": None}
    _page(source, page, None, "Page", propOrder=[status, gone, hours], **values)
    _page(source, plain, None, "Plain", propOrder=[gone], **values)
    _page(source, db, None, "Tasks", kind="database")
    _page(source, row, db, "Row", propOrder=[column])
    db_doc.get(PROPERTIES, type=Map)[column] = Map({"name": "Hours", "type": "text"})
    db_doc.get(PAGES, type=Map)[row] = Map({f"prop:{column}": "5"})
    selection = select_items(read_tree(source), [UUID(page), UUID(plain), UUID(row)])
    ids = {page: _id(), plain: _id(), row: _id()}
    columns = dict(db_doc.get(PROPERTIES, type=Map).items())
    rows = {UUID(row): (columns, db_doc.get(PAGES, type=Map)[row])}
    write_entries(source, dest, selection, ids, None, ALICE, "copy", row_values=rows)
    pages = dest.get(PAGES, type=Map)
    assert pages[ids[page]]["propOrder"] == [status, there]
    assert "propOrder" not in pages[ids[plain]]
    assert pages[ids[row]]["propOrder"] == [there]


def test_source_cleared_and_relations_rewritten() -> None:
    source: Doc[Any] = Doc()
    moved, stays, prop = _id(), _id(), _id()
    _page(source, moved, None, "Moved")
    _page(source, stays, None, "Stays", **{f"prop:{prop}": [moved]})
    selection = select_items(read_tree(source), [UUID(moved)])
    new = _id()
    assert clear_source(source, selection, {moved: new}, {}, ALICE) is not None
    pages = source.get(PAGES, type=Map)
    assert moved not in pages
    assert pages[stays][f"prop:{prop}"] == [new]


def test_filters_of_a_relation_follow_its_database_only() -> None:
    """The filters of the rows a relation offers read the columns of its database (#1011)."""
    carried, left = _id(), _id()
    filters = [{"property": "active", "op": "checked"}]
    source: Doc[Any] = Doc()
    defs = source.get(PROPERTIES, type=Map)
    for prop, database in (("with", carried), ("without", left)):
        defs[prop] = Map(
            {"name": prop, "type": "relation", "relationTo": database, "relationFilters": filters}
        )
    new = _id()
    dest: Doc[Any] = Doc()
    writer = _RootWriter(dest, {carried: new}, ALICE, 1.0)
    for prop in ("with", "without"):
        assert writer.property(defs, prop) is not None
    columns = dest.get(PROPERTIES, type=Map)
    assert columns["with"]["relationTo"] == new
    assert columns["with"]["relationFilters"] == filters
    assert not {"relationTo", "relationFilters"} & set(columns["without"].keys())


# --------------------------------------------------------------------------- the API


async def _shared(client: httpx.AsyncClient, owner: Account, name: str = "Team") -> str:
    created = await client.post("/api/v1/workspaces", headers=owner.headers, json={"name": name})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _tree(services: Any, workspace: str) -> dict[str, Any]:
    root = await services.load_doc(root_doc_id(UUID(workspace)))
    return {str(n.id): n for n in read_tree(root)}


@pytest.mark.db
async def test_move_to_another_workspace(client: httpx.AsyncClient, alice: Account) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    team = await _shared(client, alice)
    home = alice.workspace_id
    plan, sub, other = _id(), _id(), _id()
    file_id = _id()
    assert (await _upload(client, alice, file_id=file_id)).status_code in (200, 201)

    def tree(doc: Doc[Any]) -> None:
        _page(doc, plan, None, "Plan")
        _page(doc, sub, plan, "Sub")
        _page(doc, other, None, "Other")

    await _apply(services, root_doc_id(UUID(home)), tree)

    def plan_content(doc: Doc[Any]) -> None:
        _content(doc, "the sub page", pageId=sub)
        fragment = doc.get("content", type=XmlFragment)
        fragment.children.append(XmlElement("image", {"fileId": file_id}))

    await _apply(services, plan, plan_content)
    await _apply(services, other, lambda doc: _content(doc, "the plan", pageId=plan))
    thread = _id()
    await _apply(
        services,
        f"comments-{plan}",
        lambda doc: doc.get("threads", type=Map).__setitem__(
            thread, Map({"page": plan, "createdBy": alice.user_id})
        ),
    )
    await services.projector.flush()

    moved = await client.post(
        f"/api/v1/workspaces/{home}/transfers",
        headers=alice.headers,
        json={"page_ids": [plan], "destination_workspace_id": team},
    )
    assert moved.status_code == 200, moved.text
    new_plan = moved.json()["ids"][plan]
    assert moved.json()["workspace_id"] == team

    team_tree = await _tree(services, team)
    assert team_tree[new_plan].title == "Plan"
    new_sub = next(k for k, n in team_tree.items() if n.title == "Sub")
    assert str(team_tree[new_sub].parent_id) == new_plan
    home_tree = await _tree(services, home)
    assert plan not in home_tree
    assert sub not in home_tree

    content = (await services.load_doc(new_plan)).get("content", type=XmlFragment)
    link = content.children[0].children[0].diff()[0][1]["link"]
    assert link["pageId"] == new_sub
    new_file = content.children[1].attributes.get("fileId")
    assert new_file != file_id
    copied = await services.files.get(UUID(new_file))
    assert copied is not None
    assert str(copied.workspace_id) == team
    # The page left behind links to the copy.
    left = (await services.load_doc(other)).get("content", type=XmlFragment)
    assert left.children[0].children[0].diff()[0][1]["link"]["pageId"] == new_plan
    threads = (await services.load_doc(f"comments-{new_plan}")).get("threads", type=Map)
    assert thread not in threads
    assert [t["page"] for t in threads.values()] == [new_plan]
    page = await client.get(f"/api/v1/pages/{new_plan}", headers=alice.headers)
    assert page.json()["workspace_id"] == team


@pytest.mark.db
async def test_copy_keeps_the_original(client: httpx.AsyncClient, alice: Account) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    team = await _shared(client, alice)
    home = alice.workspace_id
    note, sync_id = _id(), _id()

    def tree(doc: Doc[Any]) -> None:
        _page(doc, note, None, "Note")
        doc.get(SYNCED, type=Map)[sync_id] = Map({"createdAt": 1.0})

    await _apply(services, root_doc_id(UUID(home)), tree)
    await _apply(
        services,
        note,
        lambda doc: doc.get("content", type=XmlFragment).children.append(
            XmlElement("syncedBlock", {"syncId": sync_id})
        ),
    )
    await _apply(services, sync_id, lambda doc: _content(doc, "shared"))
    await services.projector.flush()
    copied = await client.post(
        f"/api/v1/workspaces/{home}/transfers",
        headers=alice.headers,
        json={"page_ids": [note], "destination_workspace_id": team, "mode": "copy"},
    )
    assert copied.status_code == 200, copied.text
    new_note = copied.json()["ids"][note]
    assert note in await _tree(services, home)
    assert new_note in await _tree(services, team)
    block = (await services.load_doc(new_note)).get("content", type=XmlFragment).children[0]
    new_sync = block.attributes.get("syncId")
    assert new_sync != sync_id
    team_root = await services.load_doc(root_doc_id(UUID(team)))
    assert new_sync in team_root.get(SYNCED, type=Map)
    shared = (await services.load_doc(new_sync)).get("content", type=XmlFragment)
    assert str(shared.children[0].children[0]) == "shared"


@pytest.mark.db
async def test_rights_in_both_workspaces(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    team = await _shared(client, alice)
    bob = await make_account(team, "viewer")
    note = _id()
    await _apply(
        services, root_doc_id(UUID(bob.workspace_id)), lambda d: _page(d, note, None, "Mine")
    )
    await services.projector.flush()
    refused = await client.post(
        f"/api/v1/workspaces/{bob.workspace_id}/transfers",
        headers=bob.headers,
        json={"page_ids": [note], "destination_workspace_id": team},
    )
    assert refused.status_code == 403
    # Alice cannot take a page out of Bob's personal workspace.
    foreign = await client.post(
        f"/api/v1/workspaces/{bob.workspace_id}/transfers",
        headers=alice.headers,
        json={"page_ids": [note], "destination_workspace_id": team},
    )
    assert foreign.status_code == 404
    same = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/transfers",
        headers=alice.headers,
        json={"page_ids": [note], "destination_workspace_id": alice.workspace_id},
    )
    assert same.status_code == 422


@pytest.mark.db
async def test_items_of_another_workspace_are_refused(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    # #453: entries of Alice's tree keyed by the ids of Bob's items do not give them away.
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    bob = await make_account()
    page, database, row, sync_id = _id(), _id(), _id(), _id()

    def bob_tree(doc: Doc[Any]) -> None:
        _page(doc, page, None, "Secret")
        _page(doc, database, None, "Accounts", kind="database")
        _page(doc, row, database, "Row")
        doc.get(SYNCED, type=Map)[sync_id] = Map({"createdAt": 1.0})

    await _apply(services, root_doc_id(UUID(bob.workspace_id)), bob_tree)
    await _apply(services, page, lambda doc: _content(doc, "Bob's secret"))
    await _apply(
        services,
        database,
        lambda doc: doc.get(PAGES, type=Map).__setitem__(row, Map({"prop:p": "bob value"})),
    )
    await _apply(services, sync_id, lambda doc: _content(doc, "Bob's synced secret"))
    await services.projector.flush()

    home, team = alice.workspace_id, await _shared(client, alice)
    note = _id()

    def forged(doc: Doc[Any]) -> None:
        _page(doc, page, None, "Forged")
        _page(doc, database, None, "Forged base", kind="database")
        _page(doc, row, database, "Forged row")
        _page(doc, note, None, "Note")
        doc.get(SYNCED, type=Map)[sync_id] = Map({"createdAt": 1.0})

    await _apply(services, root_doc_id(UUID(home)), forged)
    await _apply(
        services,
        note,
        lambda doc: doc.get("content", type=XmlFragment).children.append(
            XmlElement("syncedBlock", {"syncId": sync_id})
        ),
    )
    await services.projector.flush()

    for chosen in (page, database, row):
        for mode in ("copy", "move"):
            refused = await client.post(
                f"/api/v1/workspaces/{home}/transfers",
                headers=alice.headers,
                json={"page_ids": [chosen], "destination_workspace_id": team, "mode": mode},
            )
            assert refused.status_code == 422, (chosen, mode, refused.text)
            assert refused.json()["code"] == "page_not_found"
    # Bob's row keeps its value; his page and synced content are not copied anywhere.
    values = (await services.load_doc(database)).get(PAGES, type=Map)[row]
    assert values["prop:p"] == "bob value"
    assert len(await _tree(services, team)) == 0

    # A page of Alice's own that shows Bob's synced content: copied without it.
    copied = await client.post(
        f"/api/v1/workspaces/{home}/transfers",
        headers=alice.headers,
        json={"page_ids": [note], "destination_workspace_id": team, "mode": "move"},
    )
    assert copied.status_code == 200, copied.text
    team_root = await services.load_doc(root_doc_id(UUID(team)))
    assert len(team_root.get(SYNCED, type=Map)) == 0
    synced = (await services.load_doc(sync_id)).get("content", type=XmlFragment)
    assert str(synced.children[0].children[0]) == "Bob's synced secret"


@pytest.mark.db
async def test_copied_database_leaves_out_the_values_of_rows_in_the_trash(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """#562: a row in the trash is not carried, and neither are its values."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    team = await _shared(client, alice)
    home = alice.workspace_id
    db, kept, trashed = _id(), _id(), _id()

    def tree(doc: Doc[Any]) -> None:
        _page(doc, db, None, "Tasks", kind="database")
        _page(doc, kept, db, "Kept")
        _page(doc, trashed, db, "Trashed", trashedAt=5.0)

    def values(doc: Doc[Any]) -> None:
        doc.get(PROPERTIES, type=Map)["note"] = Map({"name": "Note", "type": "text"})
        rows = doc.get(PAGES, type=Map)
        rows[kept] = Map({"note": "visible"})
        rows[trashed] = Map({"note": "left behind"})

    await _apply(services, root_doc_id(UUID(home)), tree)
    await _apply(services, db, values)
    await services.projector.flush()
    copied = await client.post(
        f"/api/v1/workspaces/{home}/transfers",
        headers=alice.headers,
        json={"page_ids": [db], "destination_workspace_id": team, "mode": "copy"},
    )
    assert copied.status_code == 200, copied.text
    new_db = copied.json()["ids"][db]
    team_tree = await _tree(services, team)
    under = {n.title: k for k, n in team_tree.items() if str(n.parent_id) == new_db}
    assert set(under) == {"Kept"}
    rows = (await services.load_doc(new_db)).get(PAGES, type=Map)
    assert set(rows.keys()) == {under["Kept"]}
    assert rows[under["Kept"]]["note"] == "visible"
    assert "left behind" not in str(rows.to_py())


@pytest.mark.db
async def test_rows_in_the_trash_keep_their_values_when_their_database_moves(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """#898: they stay in the workspace, where they can still be restored."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    team = await _shared(client, alice)
    home = alice.workspace_id
    db, kept, trashed, other = _id(), _id(), _id(), _id()
    image = (await _upload(client, alice)).json()["id"]

    def tree(doc: Doc[Any]) -> None:
        _page(doc, db, None, "Tasks", kind="database", aiAccess="off")
        _page(doc, kept, db, "Kept")
        _page(doc, trashed, db, "Trashed", trashedAt=5.0)
        _page(doc, other, None, "Contacts", kind="database")
        # The workspace has a property of this name, with one of the options.
        doc.get(PROPERTIES, type=Map)["home-status"] = Map(
            {
                "name": "Status",
                "type": "select",
                "options": Map({"home-open": Map({"name": "Open", "order": "a0"})}),
            }
        )

    def values(doc: Doc[Any]) -> None:
        columns = doc.get(PROPERTIES, type=Map)
        columns["note"] = Map({"name": "Note", "type": "text"})
        columns["who"] = Map({"name": "Who", "type": "relation", "relationTo": other})
        columns["shots"] = Map({"name": "Shots", "type": "files"})
        columns["status"] = Map(
            {
                "name": "Status",
                "type": "select",
                "options": Map({"open": Map({"name": "Open", "order": "a0"})}),
            }
        )
        rows = doc.get(PAGES, type=Map)
        rows[kept] = Map({"prop:note": "visible"})
        rows[trashed] = Map(
            {
                "prop:note": "still here",
                "prop:status": "open",
                "prop:who": [kept],
                "prop:shots": [{"fileId": image, "name": "a.png"}],
            }
        )

    await _apply(services, root_doc_id(UUID(home)), tree)
    await _apply(services, db, values)
    await services.projector.flush()
    # An automation follows the property of the workspace that the column becomes.
    noted = await services.automations.create(
        UUID(home),
        UUID(alice.user_id),
        Draft(
            name="On a status",
            trigger={"type": "core.property_changed", "config": {"property": "home-status"}},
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
    triggers = PageTriggers(services)
    while await triggers.dispatch_due():
        pass
    moved = await client.post(
        f"/api/v1/workspaces/{home}/transfers",
        headers=alice.headers,
        json={"page_ids": [db], "destination_workspace_id": team, "mode": "move"},
    )
    assert moved.status_code == 200, moved.text
    # The values they keep start no automation (#1051).
    while await triggers.dispatch_due():
        pass
    assert await services.automations.runs(noted.id) == []
    root = await services.load_doc(root_doc_id(UUID(home)))
    pages = root.get(PAGES, type=Map)
    assert {trashed, other} <= set(pages.keys())
    assert not {db, kept} & set(pages.keys())
    row, columns = pages[trashed], root.get(PROPERTIES, type=Map)
    assert row["trashedAt"] == 5.0
    assert (row["prop:note"], columns["note"]["name"]) == ("still here", "Note")
    assert row["prop:home-status"] == "home-open"
    assert columns["who"]["relationTo"] == other
    assert row["prop:shots"][0]["fileId"] == image
    await services.covers.flush()
    assert (await client.get(f"/api/v1/files/{image}", headers=alice.headers)).status_code == 200
    # As restricted as its database was.
    assert row["aiAccess"] == "off"
    # Nothing of it goes to the other workspace.
    new_db = moved.json()["ids"][db]
    assert "still here" not in str((await services.load_doc(new_db)).get(PAGES, type=Map).to_py())
    assert {n.title for n in (await _tree(services, team)).values()} == {"Tasks", "Kept"}


def test_ai_access_goes_along() -> None:
    """A page moved or copied out of a folder kept away from AI keeps that access (#734)."""
    source: Doc[Any] = Doc()
    folder, page, sub, free = _id(), _id(), _id(), _id()
    _page(source, folder, None, "Private", kind="folder", aiAccess="off")
    _page(source, page, folder, "Payroll")
    _page(source, sub, page, "Details", aiAccess="local")
    _page(source, free, None, "Free")
    for mode in ("move", "copy"):
        dest: Doc[Any] = Doc()
        selection = select_items(read_tree(source), [UUID(page), UUID(free)])
        ids = {page: _id(), sub: _id(), free: _id()}
        write_entries(source, dest, selection, ids, None, ALICE, mode)  # type: ignore[arg-type]
        entries = dest.get(PAGES, type=Map)
        assert entries[ids[page]]["aiAccess"] == "off"
        assert entries[ids[sub]]["aiAccess"] == "off"
        assert "aiAccess" not in entries[ids[free]]


@pytest.mark.db
async def test_what_is_written_during_a_move_goes_along(
    client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Text, comment, cell of a database, title and subpage added while files are copied."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    team = await _shared(client, alice)
    home = alice.workspace_id
    plan, base, row, sub, thread, file_id = _id(), _id(), _id(), _id(), _id(), _id()
    assert (await _upload(client, alice, file_id=file_id)).status_code in (200, 201)

    def tree(doc: Doc[Any]) -> None:
        _page(doc, plan, None, "Plan")
        _page(doc, base, plan, "Base", kind="database")
        _page(doc, row, base, "Row")

    root = root_doc_id(UUID(home))
    await _apply(services, root, tree)

    def image(doc: Doc[Any]) -> None:
        fragment = doc.get("content", type=XmlFragment)
        fragment.children.append(XmlElement("image", {"fileId": file_id}))

    def cell(value: str) -> Any:
        return lambda doc: doc.get(PAGES, type=Map).__setitem__(row, Map({"prop:x": value}))

    def resolved(value: bool) -> Any:
        entry = {"page": plan, "resolved": value}
        return lambda doc: doc.get("threads", type=Map).__setitem__(thread, Map(entry))

    await _apply(services, plan, image)
    await _apply(services, base, cell("old"))
    await _apply(services, f"comments-{plan}", resolved(False))
    await services.projector.flush()
    copy_file = services.files.copy

    async def copying(*args: Any) -> Any:
        await _apply(services, plan, lambda doc: _content(doc, "meanwhile", pageId=plan))
        await _apply(services, base, cell("new"))
        await _apply(services, f"comments-{plan}", resolved(True))
        await _apply(services, root, lambda doc: _page(doc, sub, plan, "Sub"))
        await services.projector.flush()
        return await copy_file(*args)

    monkeypatch.setattr(services.files, "copy", copying)
    moved = await client.post(
        f"/api/v1/workspaces/{home}/transfers",
        headers=alice.headers,
        json={"page_ids": [plan], "destination_workspace_id": team},
    )
    assert moved.status_code == 200, moved.text
    new = moved.json()["ids"][plan]
    content = str((await services.load_doc(new)).get("content", type=XmlFragment))
    assert content.count("meanwhile") == 1
    assert plan not in content
    assert file_id not in content
    threads = (await services.load_doc(f"comments-{new}")).get("threads", type=Map)
    assert [(t["page"], t["resolved"]) for t in threads.values()] == [(new, True)]
    team_tree = await _tree(services, team)
    assert sorted(n.title for n in team_tree.values()) == ["Base", "Plan", "Row", "Sub"]
    new_base = next(k for k, n in team_tree.items() if n.title == "Base")
    cells = (await services.load_doc(new_base)).get(PAGES, type=Map)
    assert [c["prop:x"] for c in cells.values()] == ["new"]
    assert not {plan, base, row, sub} & (await _tree(services, home)).keys()


@pytest.mark.db
async def test_two_moves_of_a_page_make_one_copy(client: httpx.AsyncClient, alice: Account) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    team = await _shared(client, alice)
    home, plan = alice.workspace_id, _id()
    await _apply(services, root_doc_id(UUID(home)), lambda doc: _page(doc, plan, None, "Plan"))
    await services.projector.flush()
    answers = await asyncio.gather(
        *(
            client.post(
                f"/api/v1/workspaces/{home}/transfers",
                headers=alice.headers,
                json={"page_ids": [plan], "destination_workspace_id": team},
            )
            for _ in range(2)
        )
    )
    assert sorted(a.status_code for a in answers) == [200, 422]
    assert [n.title for n in (await _tree(services, team)).values()] == ["Plan"]


@pytest.mark.db
async def test_a_move_stops_when_the_right_is_gone(
    client: httpx.AsyncClient, alice: Account
) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    team = await _shared(client, alice)
    home, plan = alice.workspace_id, _id()
    await _apply(services, root_doc_id(UUID(home)), lambda doc: _page(doc, plan, None, "Plan"))
    await services.projector.flush()

    async def refused() -> None:
        raise PermissionError

    user = SimpleNamespace(user=SimpleNamespace(id=UUID(alice.user_id)))
    with pytest.raises(PermissionError):
        await transfer(services, user, UUID(home), [UUID(plan)], UUID(team), None, "move", refused)
    assert plan in await _tree(services, home)
    assert not await _tree(services, team)
