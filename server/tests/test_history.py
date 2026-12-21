"""Page history (#87, ADR 0035): authors and entries recorded with each update, sessions,
block comparison, and the history API."""

import base64
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pycrdt import Doc, Map, Text, XmlFragment

from tests.conftest import Account
from trameo.blocks import Node, write_fragment
from trameo.documents.history import ContentChanges, block_diff, blocks_of, marks
from trameo.documents.tree import CONTENT, PAGES, NewItem, add_items
from trameo.sync.history import sessions_of
from trameo.sync.store import StoredChange
from trameo.sync.touched import tracking


def _p(text: str) -> Node:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def _change(
    id: int, author: UUID | None, minute: float, doc: str = "p", fields: tuple[str, ...] = ()
) -> StoredChange:
    at = datetime(2026, 12, 8, 9, 0, tzinfo=UTC) + timedelta(minutes=minute)
    return StoredChange(id=id, doc_id=doc, author_id=author, at=at, fields=fields)


# --- Pure parts -----------------------------------------------------------------------


def test_touched_entries_and_fields() -> None:
    source: Doc[Any] = Doc()
    pages = source.get(PAGES, type=Map)
    target: Doc[Any] = Doc()

    def sync() -> dict[str, list[str]] | None:
        with tracking(target, PAGES) as tracked:
            target.apply_update(source.get_update(target.get_state()))
        return tracked.record()

    with source.transaction():
        pages["a"] = Map({"title": Text("Carnet")})
    assert sync() == {"a": ["*"]}
    pages["a"]["title"].insert(6, " de voyage")
    assert sync() == {"a": ["title"]}
    pages["a"]["prop:x"] = 3
    pages["b"] = Map({"title": Text("Autre")})
    assert sync() == {"a": ["prop:x"], "b": ["*"]}
    # Sent again (a device reconnecting): nothing changed.
    with tracking(target, PAGES) as tracked:
        target.apply_update(source.get_update())
    assert tracked.record() == {}
    # A change outside the item map.
    source.get("other", type=Text).insert(0, "x")
    assert sync() is None


def test_sessions_by_author_and_pause() -> None:
    ana, bruno = uuid4(), uuid4()
    changes = [
        _change(1, ana, 0),
        _change(2, bruno, 1),
        _change(3, ana, 5),
        _change(4, ana, 14.9),  # 9.9 minutes after the previous one: same session
        _change(5, ana, 30),  # a pause: a new session
        _change(6, None, 31, doc="root", fields=("title",)),
    ]
    sessions = sessions_of(changes)
    assert [(s.author_id, [c.id for c in s.changes]) for s in sessions] == [
        (bruno, [2]),
        (ana, [1, 3, 4]),
        (ana, [5]),
        (None, [6]),
    ]
    assert sessions[1].id == 4
    assert sessions[3].fields() == {"title"}


def test_block_diff_pairs_edits() -> None:
    diff = block_diff([_p("a"), _p("b"), _p("c")], [_p("a"), _p("B"), _p("c"), _p("d")])
    assert (diff.added, diff.edited, diff.removed) == ([3], [1], 0)
    diff = block_diff([_p("a"), _p("b"), _p("c")], [_p("c")])
    assert (diff.added, diff.edited, diff.removed) == ([], [], 2)


def test_marks_follow_the_blocks_as_left() -> None:
    mine = ContentChanges()
    mine.record([_p("a")], [_p("a"), _p("b"), _p("c")])
    # Someone else changes "c" afterwards: no longer marked.
    assert marks([_p("a"), _p("b"), _p("C")], [mine]) == [(1, "added")]


# --- Through the hub and the API ------------------------------------------------------


async def _write_page(app: FastAPI, page_id: str, doc: Doc[Any], before: bytes, by: UUID) -> None:
    await app.state.services.hub.apply_server_update(page_id, doc.get_update(before), by)


async def test_history_of_a_page(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    services = app.state.services
    admin_id, alice_id = UUID(admin.user_id), UUID(alice.user_id)
    page = uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(root, [NewItem(page, "page", "Carnet")], None)
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before), admin_id)

    content: Doc[Any] = Doc()
    fragment = content.get(CONTENT, type=XmlFragment)
    write_fragment(fragment, {"type": "doc", "content": [_p("Un"), _p("Deux")]})
    await _write_page(app, str(page), content, b"\x00", admin_id)

    # Another person (the server writes for them) renames the page and adds a block.
    before = root.get_state()
    title = root.get(PAGES, type=Map)[str(page)]["title"]
    title.insert(len(str(title)), " de voyage")
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before), alice_id)
    before = content.get_state()
    with content.transaction():
        del fragment.children[0 : len(fragment.children)]
        write_fragment(fragment, {"type": "doc", "content": [_p("Un"), _p("Deux"), _p("Trois")]})
    await _write_page(app, str(page), content, before, alice_id)
    # The first author's device sends the whole page again (it reconnects): no change.
    await _write_page(app, str(page), content, b"\x00", admin_id)

    await services.projector.flush()
    response = await client.get(f"/api/v1/pages/{page}/history", headers=admin.headers)
    assert response.status_code == 200, response.text
    versions = response.json()["versions"]
    assert [v["author"]["id"] for v in versions] == [alice.user_id, admin.user_id]
    latest, first = versions
    # Stamps written with a change are not listed.
    assert latest["fields"] == ["title"]
    assert latest["blocks"] == {"added": 1, "edited": 0, "removed": 0}
    assert first["fields"] == ["*"]
    assert first["content"] is True
    assert first["blocks"]["added"] == 2
    assert first["author"]["name"] == "Admin"

    # The first version, as it was.
    state = await client.get(
        f"/api/v1/pages/{page}/history/versions/{first['id']}", headers=admin.headers
    )
    assert state.status_code == 200, state.text
    body = state.json()
    old: Doc[Any] = Doc()
    old.apply_update(base64.b64decode(body["content"]))
    assert blocks_of(old) == [_p("Un"), _p("Deux")]
    root_entry = body["entries"][0]
    assert root_entry["kind"] == "root"
    assert root_entry["values"]["title"] == "Carnet"
    assert body["marks"] == [{"index": 0, "mark": "added"}, {"index": 1, "mark": "added"}]

    # What Alice changed today: the page after her change, her block marked.
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    changes = await client.get(
        f"/api/v1/pages/{page}/history/changes",
        params={
            "author": alice.user_id,
            "start": today.isoformat(),
            "end": (today + timedelta(days=1)).isoformat(),
        },
        headers=admin.headers,
    )
    assert changes.status_code == 200, changes.text
    assert changes.json()["marks"] == [{"index": 2, "mark": "added"}]
    assert changes.json()["entries"][0]["values"]["title"] == "Carnet de voyage"

    # Nothing by Alice yesterday; no access for someone outside the workspace.
    nothing = await client.get(
        f"/api/v1/pages/{page}/history/changes",
        params={
            "author": alice.user_id,
            "start": (today - timedelta(days=1)).isoformat(),
            "end": today.isoformat(),
        },
        headers=admin.headers,
    )
    assert nothing.status_code == 404
    refused = await client.get(f"/api/v1/pages/{page}/history", headers=alice.headers)
    assert refused.status_code == 404
    unknown = await client.get(f"/api/v1/pages/{page}/history/versions/1", headers=admin.headers)
    assert unknown.status_code == 404


async def test_history_leaves_out_other_workspaces(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    """#544: Alice writes, in her own workspace, an entry with the id of Admin's page."""
    services = app.state.services
    page = uuid4()
    for account, title in ((admin, "Carnet"), (alice, "Intrus")):
        root: Doc[Any] = Doc()
        root.apply_update((await services.store.load(account.root_doc_id)).doc.get_update())
        before = root.get_state()
        add_items(root, [NewItem(page, "page", title)], None)
        await services.hub.apply_server_update(
            account.root_doc_id, root.get_update(before), UUID(account.user_id)
        )
    await services.projector.flush()
    response = await client.get(f"/api/v1/pages/{page}/history", headers=admin.headers)
    assert response.status_code == 200, response.text
    versions = response.json()["versions"]
    assert [v["author"]["id"] for v in versions] == [admin.user_id]
    state = await client.get(
        f"/api/v1/pages/{page}/history/versions/{versions[0]['id']}", headers=admin.headers
    )
    assert [e["doc_id"] for e in state.json()["entries"]] == [admin.root_doc_id]
    assert state.json()["entries"][0]["values"]["title"] == "Carnet"


async def test_activity_of_a_day(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    services = app.state.services
    admin_id = UUID(admin.user_id)
    kept, trashed, edited, made = uuid4(), uuid4(), uuid4(), uuid4()
    gone, gone_too, toto = uuid4(), uuid4(), uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(
        root,
        [NewItem(kept, "page", "Carnet"), NewItem(trashed, "page", "Brouillon")],
        None,
    )
    # A page the server wrote for nobody: only its content is changed by the account.
    add_items(root, [NewItem(edited, "page", "Recettes")], None)
    add_items(root, [NewItem(gone, "page", "Vieux"), NewItem(gone_too, "page", "Ancien")], None)
    add_items(root, [NewItem(toto, "page", "Toto")], None)
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before), None)
    before = root.get_state()
    pages = root.get(PAGES, type=Map)
    pages[str(trashed)]["trashedAt"] = 1
    pages[str(toto)]["trashedAt"] = 1
    # A change of place in the tree alone is not an edit.
    pages[str(kept)]["order"] = "b"
    # Two pages emptied from the trash: one line, whatever their number.
    del pages[str(gone)]
    del pages[str(gone_too)]
    add_items(root, [NewItem(made, "page", "Nouvelle")], None)
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(b"\x00"), admin_id)
    # Toto, moved to the trash above, is then deleted for good.
    before = root.get_state()
    del pages[str(toto)]
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before), admin_id)
    content: Doc[Any] = Doc()
    write_fragment(content.get(CONTENT, type=XmlFragment), {"type": "doc", "content": [_p("Un")]})
    await _write_page(app, str(edited), content, b"\x00", admin_id)
    await services.projector.flush()

    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    period = {"start": today.isoformat(), "end": (today + timedelta(days=1)).isoformat()}
    response = await client.get("/api/v1/me/activity", params=period, headers=admin.headers)
    assert response.status_code == 200, response.text
    items = {item["page_id"]: item for item in response.json()["items"]}
    assert items[str(edited)]["edited"] is True
    assert items[str(edited)]["created"] is False
    assert items[str(edited)]["workspace_id"] == admin.workspace_id
    assert items[str(made)]["created"] is True
    assert items[str(made)]["title"] == "Nouvelle"
    assert items[str(trashed)]["deleted"] is True
    assert items[str(trashed)]["trashed"] is True
    assert str(gone) not in items
    assert str(gone_too) not in items
    # Its deletion stays, as it was, though it cannot be opened any more.
    assert items[str(toto)]["purged"] is True
    assert items[str(toto)]["deleted"] is True
    assert items[str(toto)]["title"] == "Toto"
    erased = response.json()["erased"]
    assert erased["count"] == 3
    assert len(erased["workspace_names"]) == 1
    # The whole root sent again by the account: entries already there are not created.
    assert str(kept) not in items

    # Someone else's day: nothing; a period longer than a day: refused.
    other = await client.get("/api/v1/me/activity", params=period, headers=alice.headers)
    assert other.json() == {"items": [], "erased": None}
    too_long = await client.get(
        "/api/v1/me/activity",
        params={"start": today.isoformat(), "end": (today + timedelta(days=3)).isoformat()},
        headers=admin.headers,
    )
    assert too_long.status_code == 400
