"""Synced blocks (ADR 0028): expansion, rights, search, export and other locations."""

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, XmlFragment

from tests.conftest import Account
from trameo.blocks import Node, collect_synced_ids, expand_synced, write_fragment
from trameo.blocks.synced import MAX_CHARS, MAX_NODES
from trameo.documents import projected_nodes
from trameo.documents.tree import (
    CONTENT,
    NewItem,
    add_items,
    mark_synced_removed,
    page_in_tree,
)
from trameo.identity import SessionUser


def _doc(*blocks: Node) -> dict[str, Any]:
    return {"type": "doc", "content": list(blocks)}


def _p(text: str) -> Node:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def _synced(sync_id: UUID) -> Node:
    return {"type": "syncedBlock", "attrs": {"syncId": str(sync_id)}}


def _page_doc(*blocks: Node) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    write_fragment(doc.get(CONTENT, type=XmlFragment), _doc(*blocks))
    return doc


async def test_expansion_follows_nesting_and_stops_on_cycles() -> None:
    a, b, missing = uuid4(), uuid4(), uuid4()
    contents: dict[UUID, Node] = {
        a: _doc(_p("in A"), _synced(b)),
        # B shows A again: the cycle is cut.
        b: _doc(_p("in B"), _synced(a)),
    }
    calls: list[UUID] = []

    async def load(sync_id: UUID) -> Node | None:
        calls.append(sync_id)
        return contents.get(sync_id)

    page = _doc(_p("top"), _synced(a), _synced(missing), _synced(a))
    assert collect_synced_ids(page) == [a, missing]
    expanded = await expand_synced(page, load)
    first = expanded["content"][1]
    assert first["content"][0] == _p("in A")
    inner_b = first["content"][1]
    assert inner_b["content"][0] == _p("in B")
    # A inside B inside A: left empty.
    assert "content" not in inner_b["content"][1]
    assert "content" not in expanded["content"][2]
    assert expanded["content"][3] == first
    # Each content is read once.
    assert sorted(calls, key=str) == sorted([a, b, missing], key=str)
    # The original is left untouched.
    assert "content" not in page["content"][1]


def test_synced_contents_are_projected_with_the_tree() -> None:
    root: Doc[Any] = Doc()
    page, sync_id = uuid4(), uuid4()
    add_items(root, [NewItem(page, "page", "P")], None, synced=[sync_id])
    nodes = {node.id: node for node in projected_nodes(root)}
    assert nodes[page].kind == "page"
    assert nodes[sync_id].kind == "synced"
    assert nodes[sync_id].parent_id is None
    assert page_in_tree(root, sync_id)
    assert root.get("synced", type=Map)[str(sync_id)]["createdAt"] > 0
    # Removed by the clean-up (#35): kept as an entry, no longer projected.
    assert mark_synced_removed(root, [sync_id, uuid4()], 1000.0)
    assert root.get("synced", type=Map)[str(sync_id)]["removedAt"] == 1000.0
    assert sync_id not in {node.id for node in projected_nodes(root)}
    assert not page_in_tree(root, sync_id)
    assert mark_synced_removed(root, [sync_id], 2000.0) == b""


async def _write(app: FastAPI, doc_id: str, doc: Doc[Any]) -> None:
    await app.state.services.hub.apply_server_update(doc_id, doc.get_update())


async def _settle(app: FastAPI) -> None:
    services = app.state.services
    await services.projector.flush()
    await services.indexer.flush()
    await services.indexer.catch_up()
    await services.indexer.flush()


async def _principal(app: FastAPI, account: Account) -> SessionUser:
    users = await app.state.services.identity.users_by_ids([UUID(account.user_id)])
    return SessionUser(users[UUID(account.user_id)], b"test")


async def _search(client: httpx.AsyncClient, account: Account, q: str) -> list[str]:
    response = await client.get(
        "/api/v1/search",
        params={"q": q, "workspace_id": account.workspace_id},
        headers=account.headers,
    )
    assert response.status_code == 200, response.text
    return [hit["title"] for hit in response.json()["hits"]]


async def test_synced_block_shown_in_two_pages(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    services = app.state.services
    services.indexer.delay = 0.05
    first, second, sync_id = uuid4(), uuid4(), uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(
        root,
        [NewItem(first, "page", "Premier carnet"), NewItem(second, "page", "Second carnet")],
        None,
        synced=[sync_id],
    )
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    content = _page_doc(_p("Xylophonique partagé"))
    await _write(app, str(sync_id), content)
    await _write(app, str(first), _page_doc(_p("Début"), _synced(sync_id)))
    await _write(app, str(second), _page_doc(_synced(sync_id), _p("Fin")))
    await _settle(app)

    # Rights: those of the workspace, like its pages.
    authorize = services.authorizer
    assert await authorize(await _principal(app, admin), str(sync_id), "write") == "allow"
    assert await authorize(await _principal(app, alice), str(sync_id), "read") == "deny"

    # Search: both pages are found by the shared text, never the content itself.
    assert sorted(await _search(client, admin, "xylophonique")) == [
        "Premier carnet",
        "Second carnet",
    ]
    # The listing of the tree leaves the synced content out.
    listed = await client.get(
        f"/api/v1/workspaces/{admin.workspace_id}/pages", headers=admin.headers
    )
    assert str(sync_id) not in {p["id"] for p in listed.json()}

    # Other locations.
    response = await client.get(f"/api/v1/pages/{sync_id}/synced-locations", headers=admin.headers)
    assert response.status_code == 200, response.text
    assert sorted(item["page_id"] for item in response.json()) == sorted([str(first), str(second)])
    refused = await client.get(f"/api/v1/pages/{sync_id}/synced-locations", headers=alice.headers)
    assert refused.status_code == 404
    not_synced = await client.get(f"/api/v1/pages/{first}/synced-locations", headers=admin.headers)
    assert not_synced.status_code == 404

    # Markdown export: the content at its place.
    exported = await client.get(f"/api/v1/pages/{second}/markdown", headers=admin.headers)
    assert exported.status_code == 200, exported.text
    assert exported.text.endswith("# Second carnet\n\nXylophonique partagé\n\nFin\n")

    # Editing the shared content indexes the pages that show it again.
    with content.transaction():
        fragment = content.get(CONTENT, type=XmlFragment)
        del fragment.children[0]
        write_fragment(fragment, _doc(_p("Tatouesque")))
    await services.hub.apply_server_update(str(sync_id), content.get_update())
    await _settle(app)
    assert await _search(client, admin, "xylophonique") == []
    assert sorted(await _search(client, admin, "tatouesque")) == ["Premier carnet", "Second carnet"]


async def test_a_page_cannot_show_a_synced_content_of_another_workspace(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    services = app.state.services
    services.indexer.delay = 0.05
    secret = uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(root, [], None, synced=[secret])
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    await _write(app, str(secret), _page_doc(_p("Mot de passe du coffre")))

    page = uuid4()
    theirs: Doc[Any] = Doc()
    theirs.apply_update((await services.store.load(alice.root_doc_id)).doc.get_update())
    before = theirs.get_state()
    add_items(theirs, [NewItem(page, "page", "Curieuse")], None)
    await services.hub.apply_server_update(alice.root_doc_id, theirs.get_update(before))
    await _write(app, str(page), _page_doc(_synced(secret)))
    await _settle(app)

    assert await _search(client, alice, "coffre") == []
    exported = await client.get(f"/api/v1/pages/{page}/markdown", headers=alice.headers)
    assert exported.status_code == 200, exported.text
    assert "coffre" not in exported.text


async def _orphans(app: FastAPI, among: set[UUID]) -> set[UUID]:
    """The orphans among some contents (other tests leave theirs)."""
    from sqlalchemy import text

    async with app.state.services.engine.connect() as conn:
        rows = await conn.execute(text("SELECT content_id FROM synced_orphans"))
        return {row[0] for row in rows} & among


async def test_contents_no_page_shows_are_removed_after_the_grace_period(
    app: FastAPI, admin: Account, alice: Account
) -> None:
    """#35: orphans are found by the indexer (through nested contents, never kept alive by
    another workspace), leave the list once shown again, and are removed at last."""
    from datetime import timedelta

    from trameo.api.synced_cleanup import remove_orphans

    services = app.state.services
    services.indexer.delay = 0.05
    page = uuid4()
    shown, nested, alone, inside_alone, foreign = (uuid4() for _ in range(5))
    mine = {shown, nested, alone, inside_alone, foreign}
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(
        root,
        [NewItem(page, "page", "Carnet")],
        None,
        synced=[shown, nested, alone, inside_alone, foreign],
    )
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    await _write(app, str(shown), _page_doc(_p("montré"), _synced(nested)))
    await _write(app, str(nested), _page_doc(_p("imbriqué")))
    await _write(app, str(alone), _page_doc(_synced(inside_alone)))
    await _write(app, str(inside_alone), _page_doc(_p("dans l'orphelin")))
    await _write(app, str(foreign), _page_doc(_p("collé ailleurs")))
    page_doc = _page_doc(_p("Début"), _synced(shown))
    await _write(app, str(page), page_doc)
    # A page of another workspace shows `foreign`: that does not keep it.
    theirs: Doc[Any] = Doc()
    theirs.apply_update((await services.store.load(alice.root_doc_id)).doc.get_update())
    other = uuid4()
    before = theirs.get_state()
    add_items(theirs, [NewItem(other, "page", "Ailleurs")], None)
    await services.hub.apply_server_update(alice.root_doc_id, theirs.get_update(before))
    await _write(app, str(other), _page_doc(_synced(foreign)))
    await _settle(app)
    await services.search.refresh_orphans(UUID(admin.workspace_id))
    assert await _orphans(app, mine) == {alone, inside_alone, foreign}

    # The page no longer shows `shown`: it and the content inside it become orphans.
    with page_doc.transaction():
        del page_doc.get(CONTENT, type=XmlFragment).children[1]
    await services.hub.apply_server_update(str(page), page_doc.get_update())
    await _settle(app)
    assert await _orphans(app, mine) == {alone, inside_alone, foreign, shown, nested}
    # Shown again (undo): they leave the list.
    with page_doc.transaction():
        write_fragment(page_doc.get(CONTENT, type=XmlFragment), _doc(_synced(shown)))
    await services.hub.apply_server_update(str(page), page_doc.get_update())
    await _settle(app)
    assert await _orphans(app, mine) == {alone, inside_alone, foreign}

    # Not yet past the grace period: nothing removed.
    assert await remove_orphans(services, timedelta(days=30)) == 0
    assert await remove_orphans(services, timedelta(0)) >= 3
    await _settle(app)
    assert await _orphans(app, mine) == set()
    current = await services.load_doc(admin.root_doc_id)
    contents = current.get("synced", type=Map)
    for removed in (alone, inside_alone, foreign):
        assert contents[str(removed)]["removedAt"] > 0
        assert not page_in_tree(current, removed)
        assert (await services.store.load(str(removed))).doc.get_update() == Doc().get_update()
    assert "removedAt" not in contents[str(shown)]
    assert page_in_tree(current, shown)
    # Removed contents are never orphans again.
    await services.search.refresh_orphans(UUID(admin.workspace_id))
    assert await _orphans(app, mine) == set()


async def test_a_page_showing_a_template_is_reindexed_when_its_access_changes(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    """A database row shows its template's content (#347); it is read again when the
    template's AI access changes, so its indexed text no longer shows a template a model
    may not read (#699)."""
    services = app.state.services
    services.indexer.delay = 0.05
    database, template, row = uuid4(), uuid4(), uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(
        root,
        [
            NewItem(database, "database", "Base"),
            NewItem(template, "page", "Modèle", template=True),
            NewItem(row, "page", "Ligne", parent_id=database),
        ],
        None,
    )
    with root.transaction():
        root.get("pages", type=Map)[str(database)]["contentTemplate"] = str(template)
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    await _write(app, str(template), _page_doc(_p("Abracadabrantesque")))
    await _write(app, str(row), _page_doc({"type": "templateContent"}))
    await _settle(app)

    # The row is found by the text of the template it shows.
    assert "Ligne" in await _search(client, admin, "abracadabrantesque")

    # The template is turned off: the row is read again and no longer shows it.
    before = root.get_state()
    with root.transaction():
        root.get("pages", type=Map)[str(template)]["aiAccess"] = "off"
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    await _settle(app)
    assert "Ligne" not in await _search(client, admin, "abracadabrantesque")


@pytest.mark.parametrize("text", ["x", "x" * 300_000])
async def test_contents_shown_many_times_are_limited(text: str) -> None:
    """Each content shows the next one several times: the page does not grow without limit."""
    ids = [uuid4() for _ in range(8)]

    def shown(index: int) -> list[Node]:
        if index == len(ids):
            return []
        return [{"type": "syncedBlock", "attrs": {"syncId": str(ids[index])}}] * 12

    async def load(sync_id: UUID) -> Node | None:
        paragraph = {"type": "paragraph", "content": [{"type": "text", "text": text}]}
        return {"type": "doc", "content": [paragraph, *shown(ids.index(sync_id) + 1)]}

    expanded = await expand_synced({"type": "doc", "content": shown(0)}, load)
    nodes = chars = 0
    stack = [expanded]
    while stack:
        node = stack.pop()
        nodes += 1
        chars += len(node.get("text", ""))
        stack.extend(node.get("content", []))
    assert nodes < 2 * MAX_NODES
    assert chars < MAX_CHARS + 300_000
    # What fits is shown.
    assert expanded["content"][0]["content"][0]["type"] == "paragraph"
