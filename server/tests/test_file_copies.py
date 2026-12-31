"""A copy of a page gives no access to a file that nobody who may read it shared there."""

import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map

from tests.conftest import Account, MakeAccount
from tests.test_files import PNG, _page_doc, _services
from tests.test_workspace_archive import _export_trameo, _import
from trameo.documents.tree import NewItem, add_items

pytestmark = pytest.mark.db


async def _workspace(client: httpx.AsyncClient, owner: Account) -> dict[str, Any]:
    made = await client.post("/api/v1/workspaces", headers=owner.headers, json={"name": "Team"})
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _upload(client: httpx.AsyncClient, owner: Account) -> str:
    image = str(uuid.uuid4())
    sent = await client.put(
        f"/api/v1/workspaces/{owner.workspace_id}/files/{image}?name=a.png",
        headers={**owner.headers, "Content-Type": "image/png"},
        content=PNG,
    )
    assert sent.status_code < 300, sent.text
    return image


def _citing(image: str) -> bytes:
    return _page_doc({"type": "image", "attrs": {"fileId": image, "name": "a.png"}}).get_update()


@pytest.mark.parametrize("by_its_owner", [False, True])
@pytest.mark.parametrize("way", ["merge", "template", "paste", "copy", "move"])
async def test_a_copy_gives_no_access_of_its_own(
    app: FastAPI,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
    way: str,
    by_its_owner: bool,
) -> None:
    services = _services(app)
    team = await _workspace(client, admin)
    other = await make_account(team["id"], "editor")
    owner = await make_account(team["id"], "owner")
    second = await _workspace(client, owner)
    carried = way in ("copy", "move")
    reader = await make_account((second if carried else team)["id"], "viewer")
    # In the page, and as the cover of the page.
    image, cover = await _upload(client, owner), await _upload(client, owner)

    source, target = uuid.uuid4(), uuid.uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(source, "page", "Source"), NewItem(target, "page", "Target")], None)
    entry = root.get("pages", type=Map)[str(source)]
    entry["cover"] = {"fileId": cover}
    if way == "template":
        entry["template"] = True
    author = uuid.UUID((owner if by_its_owner else other).user_id)
    await services.hub.apply_server_update(team["root_doc_id"], root.get_update(), author)
    await services.projector.flush()
    await services.hub.apply_server_update(str(source), _citing(image), author)
    await services.references.flush()
    await services.covers.flush()

    if way == "paste":
        writer = uuid.UUID(owner.user_id)
        await services.hub.apply_server_update(str(target), _citing(image), writer)
    else:
        if way == "merge":
            url, body = f"/api/v1/pages/{target}/merge", {"page_id": str(source)}
        elif way == "template":
            url = f"/api/v1/workspaces/{team['id']}/pages"
            body = {"title": "New", "template_id": str(source)}
        else:
            url = f"/api/v1/workspaces/{team['id']}/transfers"
            body = {
                "page_ids": [str(source)],
                "destination_workspace_id": second["id"],
                "mode": way,
            }
        done = await client.post(url, headers=owner.headers, json=body)
        assert done.status_code < 300, done.text
    await services.references.flush()
    await services.covers.flush()

    expected = 200 if by_its_owner else 404
    for file in (image, cover) if way != "merge" else (image,):
        read = await client.get(f"/api/v1/files/{file}", headers=reader.headers)
        assert read.status_code == expected, (file == cover, read.text[:200])


async def test_an_imported_archive_gives_no_access_to_a_file_it_lacks(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """Whoever exported the workspace could not read these files: importing it is not enough."""
    services = _services(app)
    team = await _workspace(client, admin)
    owner = await make_account(team["id"], "editor")
    image, cover = await _upload(client, owner), await _upload(client, owner)
    page = uuid.uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(page, "page", "Source")], None)
    root.get("pages", type=Map)[str(page)]["cover"] = {"fileId": cover}
    author = uuid.UUID(admin.user_id)
    await services.hub.apply_server_update(team["root_doc_id"], root.get_update(), author)
    await services.projector.flush()
    await services.hub.apply_server_update(str(page), _citing(image), author)
    await services.references.flush()
    await services.covers.flush()

    archive = await _export_trameo(client, admin, team["id"], pages=1, files=0)
    copy = (await _import(client, owner, archive))["workspace_id"]
    await services.references.flush()
    await services.covers.flush()
    reader = await make_account(copy, "viewer")
    for file in (image, cover):
        read = await client.get(f"/api/v1/files/{file}", headers=reader.headers)
        assert read.status_code == 404
