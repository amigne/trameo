"""The public API (#213): a script with a token lists the tree, reads a page as Markdown,
creates a page from Markdown, writes it and sets its properties; the public document."""

import json
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import Doc, Map

from tests.conftest import Account
from tests.test_automation_actions import _apply
from trameo.api.app import create_app
from trameo.api.public import PUBLIC_OPERATIONS, public_openapi
from trameo.documents import NewItem, add_items
from trameo.documents.properties import PROPERTIES, root_entry
from trameo.workspaces.service import root_doc_id

PROP = "0b0e4f4e-7d1c-4a5e-9d6e-1f0a2b3c4d5e"


def test_public_document() -> None:
    full = create_app().openapi()
    ids = {o["operationId"] for item in full["paths"].values() for o in item.values()}
    assert ids >= PUBLIC_OPERATIONS
    public = public_openapi(full)
    kept = {o["operationId"] for item in public["paths"].values() for o in item.values()}
    assert kept == PUBLIC_OPERATIONS
    assert "/api/v1/me/tokens" not in public["paths"]
    assert public["components"]["securitySchemes"]["token"]["scheme"] == "bearer"
    # Every schema used is there.
    refs = {part.split('"')[0] for part in json.dumps(public).split('"#/components/schemas/')[1:]}
    assert refs <= set(public["components"]["schemas"])


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _token(client: httpx.AsyncClient, owner: Account, access: str) -> dict[str, str]:
    response = await client.post(
        "/api/v1/me/tokens", headers=owner.headers, json={"name": "Script", "access": access}
    )
    assert response.status_code == 201, response.text
    return _bearer(response.json()["token"])


pytestmark = pytest.mark.db


async def test_a_script_with_a_token(client: httpx.AsyncClient, alice: Account) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    headers = await _token(client, alice, "write")
    created = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Ops"})
    workspace = created.json()["id"]
    root_id = root_doc_id(UUID(workspace))

    def status_property(doc: Doc[Any]) -> None:
        doc.get(PROPERTIES, type=Map)[PROP] = Map({"name": "Status", "type": "text", "order": "a0"})

    await _apply(services, root_id, status_property)

    spaces = await client.get("/api/v1/workspaces", headers=headers)
    assert workspace in [w["id"] for w in spaces.json()]
    folder = await client.post(
        f"/api/v1/workspaces/{workspace}/pages",
        headers=headers,
        json={"title": "Notes", "markdown": "# Index"},
    )
    assert folder.status_code == 201, folder.text
    notes = folder.json()["id"]
    made = await client.post(
        f"/api/v1/workspaces/{workspace}/pages",
        headers=headers,
        json={
            "title": "Release",
            "parent_id": notes,
            "markdown": "## Steps\n\n- [ ] Tag\n- [x] Build\n\nSee [[Notes]].",
            "properties": {"Status": "draft"},
        },
    )
    assert made.status_code == 201, made.text
    release = made.json()["id"]

    tree = (await client.get(f"/api/v1/workspaces/{workspace}/pages", headers=headers)).json()
    by_id = {p["id"]: p for p in tree}
    assert by_id[release]["title"] == "Release"
    assert by_id[release]["parent_id"] == notes

    markdown = await client.get(f"/api/v1/pages/{release}/markdown", headers=headers)
    assert markdown.status_code == 200, markdown.text
    assert "## Steps" in markdown.text
    assert "- [x] Build" in markdown.text
    assert "Notes" in markdown.text

    added = await client.post(
        f"/api/v1/pages/{release}/content", headers=headers, json={"markdown": "Done **today**."}
    )
    assert added.status_code == 200, added.text
    text = (await client.get(f"/api/v1/pages/{release}/markdown", headers=headers)).text
    assert text.index("## Steps") < text.index("Done **today**.")
    replaced = await client.post(
        f"/api/v1/pages/{release}/content",
        headers=headers,
        json={"markdown": "Only this.", "mode": "replace"},
    )
    assert replaced.status_code == 200
    text = (await client.get(f"/api/v1/pages/{release}/markdown", headers=headers)).text
    assert "Only this." in text
    assert "Steps" not in text

    changed = await client.patch(
        f"/api/v1/pages/{release}/properties", headers=headers, json={"values": {"Status": "done"}}
    )
    assert changed.status_code == 200, changed.text
    root = await services.load_doc(root_id)
    entry = root_entry(root, UUID(release))
    assert entry is not None
    assert entry[f"prop:{PROP}"] == "done"
    assert entry["editedBy"] == alice.user_id

    # The history shows the token's owner.
    history = await client.get(f"/api/v1/pages/{release}/history", headers=alice.headers)
    assert history.status_code == 200, history.text
    assert alice.user_id in json.dumps(history.json())

    wrong = await client.patch(
        f"/api/v1/pages/{release}/properties", headers=headers, json={"values": {"Nope": "x"}}
    )
    assert wrong.status_code == 422
    assert wrong.json()["code"] == "page_write_refused"
    outside = await client.post(
        f"/api/v1/workspaces/{workspace}/pages",
        headers=headers,
        json={"title": "X", "parent_id": alice.workspace_id},
    )
    assert outside.status_code == 422


async def test_read_only_token_never_writes(client: httpx.AsyncClient, alice: Account) -> None:
    headers = await _token(client, alice, "read")
    pages = await client.get(f"/api/v1/workspaces/{alice.workspace_id}/pages", headers=headers)
    assert pages.status_code == 200
    refused = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages", headers=headers, json={"title": "No"}
    )
    assert refused.status_code == 403
    assert refused.json()["code"] == "token_read_only"


async def test_a_refused_property_leaves_no_page(client: httpx.AsyncClient, alice: Account) -> None:
    """#1155: under a page or a database, a new page is written whole or not at all."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    created = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Whole"})
    pages = f"/api/v1/workspaces/{created.json()['id']}/pages"
    base = uuid4()
    tree = add_items(Doc(), [NewItem(base, "database", "Base")], None)
    await services.hub.apply_server_update(root_doc_id(UUID(created.json()["id"])), tree, None)
    await services.projector.flush()

    def status_column(doc: Doc[Any]) -> None:
        doc.get(PROPERTIES, type=Map)[PROP] = Map({"name": "Status", "type": "text", "order": "a0"})

    await _apply(services, str(base), status_column)
    for parent in (None, str(base)):
        refused = await client.post(
            pages,
            headers=alice.headers,
            json={
                "title": "Dup",
                "markdown": "text",
                "parent_id": parent,
                "properties": {"Nope": "x"},
            },
        )
        assert refused.status_code == 422, refused.text
    listed = await client.get(pages, headers=alice.headers)
    assert [page["title"] for page in listed.json()] == ["Base"]
    row = await client.post(
        pages,
        headers=alice.headers,
        json={
            "title": "Row",
            "markdown": "text",
            "parent_id": str(base),
            "properties": {"Status": "done"},
        },
    )
    assert row.status_code == 201, row.text
    entry = root_entry(await services.load_doc(str(base)), UUID(row.json()["id"]))
    assert entry is not None
    assert "done" in str(entry.to_py())
    shown = await client.get(f"/api/v1/pages/{row.json()['id']}/markdown", headers=alice.headers)
    assert "text" in shown.text
