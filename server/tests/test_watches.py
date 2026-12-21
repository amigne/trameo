"""Watched pages (#89): watching a page, its subpages or a workspace, and the
notifications the changes of others make, one per page while unread."""

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text, XmlElement, XmlFragment, XmlText

from tests.conftest import Account, MakeAccount
from trameo.api.page_watches import PageWatchers
from trameo.documents.tree import PAGES
from trameo.workspaces.service import root_doc_id

pytestmark = pytest.mark.db


async def _change(services: Any, doc_id: str, author: UUID, change: Any) -> None:
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    before = doc.get_state()
    with doc.transaction():
        change(doc)
    await services.hub.apply_server_update(doc_id, doc.get_update(before), author)


def _write(text: str) -> Any:
    def change(doc: Doc[Any]) -> None:
        fragment = doc.get("content", type=XmlFragment)
        fragment.children.append(XmlElement("paragraph", {}, [XmlText(text)]))

    return change


async def _name(client: httpx.AsyncClient, account: Account) -> str:
    session = await client.get("/api/v1/auth/session", headers=account.headers)
    return str(session.json()["user"]["name"])


async def _titles(client: httpx.AsyncClient, account: Account) -> list[tuple[str, int]]:
    response = await client.get("/api/v1/notifications", headers=account.headers)
    return sorted((n["title"], n["count"]) for n in response.json()["items"])


async def test_watched_pages(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    services = app.state.services
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "W"})
    workspace_id = UUID(made.json()["id"])
    editor = await make_account(str(workspace_id), "editor")
    viewer = await make_account(str(workspace_id), "viewer")
    admin_id, editor_id = UUID(admin.user_id), UUID(editor.user_id)
    root_id = root_doc_id(workspace_id)
    folder, page, other = uuid4(), uuid4(), uuid4()

    def setup(doc: Doc[Any]) -> None:
        pages = doc.get(PAGES, type=Map)
        for page_id, parent, title, kind in (
            (folder, None, "Trips", "folder"),
            (page, str(folder), "Lisbon", "page"),
            (other, None, "Budget", "page"),
        ):
            pages[str(page_id)] = Map(
                {
                    "kind": kind,
                    "parent": parent,
                    "order": "a0",
                    "title": Text(title),
                    "trashedAt": None,
                }
            )

    dispatcher = PageWatchers(services)
    await dispatcher.dispatch_due()
    await _change(services, root_id, admin_id, setup)
    await services.projector.flush()
    while await dispatcher.dispatch_due():
        pass

    url = f"/api/v1/pages/{folder}/watch"
    watched = await client.put(url, headers=editor.headers, json={"subpages": True})
    assert watched.json() == {
        "watching": True,
        "subpages": True,
        "via_page_id": None,
        "via_page_title": None,
        "via_workspace": False,
    }
    below = (await client.get(f"/api/v1/pages/{page}/watch", headers=editor.headers)).json()
    assert (below["watching"], below["via_page_id"], below["via_page_title"]) == (
        False,
        str(folder),
        "Trips",
    )
    ws = await client.put(f"/api/v1/workspaces/{workspace_id}/watch", headers=viewer.headers)
    assert ws.json() == {"watching": True}
    seen = (await client.get(f"/api/v1/pages/{other}/watch", headers=viewer.headers)).json()
    assert seen["via_workspace"] is True

    # Someone else edits a page below the folder, and another page.
    await _change(services, str(page), admin_id, _write("Day one"))
    await _change(
        services,
        root_id,
        admin_id,
        lambda doc: doc.get(PAGES, type=Map)[str(other)].__setitem__("icon", "💶"),
    )
    while await dispatcher.dispatch_due():
        pass
    admin_name = await _name(client, admin)
    lisbon = f"{admin_name} changed “Lisbon”"
    budget = f"{admin_name} changed “Budget”"
    assert await _titles(client, editor) == [(lisbon, 1)]
    assert await _titles(client, viewer) == [(budget, 1), (lisbon, 1)]

    # More changes within the hour: the same notification, not a new one; one's own
    # changes tell nobody about themselves.
    await _change(services, str(page), admin_id, _write("Day two"))
    await _change(services, str(page), editor_id, _write("Day three"))
    while await dispatcher.dispatch_due():
        pass
    editor_name = await _name(client, editor)
    assert await _titles(client, editor) == [(lisbon, 2)]
    assert await _titles(client, viewer) == [
        (budget, 1),
        (f"{editor_name} changed “Lisbon”", 3),
    ]

    listed = (await client.get("/api/v1/watches", headers=editor.headers)).json()
    assert [(w["page_id"], w["title"], w["subpages"]) for w in listed] == [
        (str(folder), "Trips", True)
    ]
    listed = (await client.get("/api/v1/watches", headers=viewer.headers)).json()
    assert [(w["page_id"], w["workspace_name"]) for w in listed] == [(None, "W")]

    # Unwatched: nothing more.
    await client.delete(url, headers=editor.headers)
    await client.post("/api/v1/notifications/read", headers=editor.headers, json={})
    await _change(services, str(page), admin_id, _write("Day four"))
    while await dispatcher.dispatch_due():
        pass
    unread = (await client.get("/api/v1/notifications", headers=editor.headers)).json()
    assert [n for n in unread["items"] if not n["read"]] == []
    assert (await client.get("/api/v1/watches", headers=editor.headers)).json() == []


async def test_watch_needs_access(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "X"})
    other = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Y"})
    stranger = await make_account(other.json()["id"], "editor")
    workspace_id = made.json()["id"]
    refused = await client.put(f"/api/v1/workspaces/{workspace_id}/watch", headers=stranger.headers)
    assert refused.status_code == 404
    refused = await client.put(f"/api/v1/pages/{uuid4()}/watch", headers=stranger.headers, json={})
    assert refused.status_code == 404


async def test_workspace_watch_read_and_unwatched(
    client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#562: the state of a workspace watch, and its end, for members only."""
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "W"})
    workspace_id = made.json()["id"]
    viewer = await make_account(workspace_id, "viewer")
    url = f"/api/v1/workspaces/{workspace_id}/watch"
    assert (await client.get(url, headers=viewer.headers)).json() == {"watching": False}
    assert (await client.put(url, headers=viewer.headers)).json() == {"watching": True}
    assert (await client.get(url, headers=viewer.headers)).json() == {"watching": True}
    # The admin's own state is apart.
    assert (await client.get(url, headers=admin.headers)).json() == {"watching": False}
    ended = await client.delete(url, headers=viewer.headers)
    assert (ended.status_code, ended.json()) == (200, {"watching": False})
    assert (await client.get(url, headers=viewer.headers)).json() == {"watching": False}
    assert (await client.get("/api/v1/watches", headers=viewer.headers)).json() == []

    other = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "V"})
    stranger = await make_account(other.json()["id"], "editor")
    for method in ("GET", "DELETE"):
        refused = await client.request(method, url, headers=stranger.headers)
        assert refused.status_code == 404, method
