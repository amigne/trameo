"""Default width of pages (#1039): a setting of the workspace, and one of each person for
the reading list, given to a page when it is created, whatever creates it."""

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc

from tests.conftest import Account, MakeAccount
from tests.test_automation_actions import ME, VARS, _root
from tests.test_import import _wait, zip_bytes
from tests.test_workspace_archive import _export_trameo, _import
from trameo.automations.service import Draft
from trameo.documents.automation_ops import create_page, root_entry
from trameo.documents.rows import add_row
from trameo.documents.tree import NewItem, add_items, read_tree
from trameo.identity.preferences import Preferences
from trameo.transfer.workspace_archive import parse_manifest
from trameo.workspaces.service import root_doc_id


def _width(root: Doc[Any], page_id: UUID) -> object:
    entry = root_entry(root, page_id)
    assert entry is not None
    return entry.get("width")


def test_a_page_takes_the_width_of_its_template_first() -> None:
    top, narrow, plain, full = uuid4(), uuid4(), uuid4(), uuid4()
    root = _root(
        (top, {"template": True, "width": "full"}),
        (narrow, {"template": True, "templateParent": str(top), "width": "narrow"}),
        (plain, {"template": True}),
        (full, {"template": True, "templateParent": str(top)}),
    )

    def made(template: UUID | None, **options: Any) -> object:
        page_id, _, _ = create_page(
            root,
            title="A",
            parent=None,
            template_id=template,
            created_by=ME,
            variables=VARS,
            **options,
        )
        return _width(root, page_id)

    assert made(None) is None
    assert made(None, width="wide") == "wide"
    assert made(plain, width="wide") == "wide"
    assert made(narrow, width="wide") == "narrow"
    assert made(full, width="wide") == "full"
    assert made(full) == "full"


def test_added_items_keep_the_width_they_come_with() -> None:
    root: Doc[Any] = Doc()
    plain, narrow, full, base, folder, template = (uuid4() for _ in range(6))
    add_items(
        root,
        [
            NewItem(plain, "page", "Plain"),
            NewItem(narrow, "page", "Narrow", width="narrow"),
            NewItem(full, "page", "Full", width="full"),
            NewItem(base, "database", "Base"),
            NewItem(folder, "folder", "Folder"),
            NewItem(template, "page", "Template", template=True),
        ],
        None,
        default_width="wide",
    )
    assert [_width(root, i) for i in (plain, narrow, full)] == ["wide", "narrow", "full"]
    # A database keeps its own default; a template gives none until one is chosen.
    assert [_width(root, i) for i in (base, folder, template)] == [None, None, None]
    row = add_row(root, Doc(), base, "Row", {}, ME, [], "full")
    assert _width(root, row.row_id) == "full"


def test_an_unknown_width_is_read_as_none() -> None:
    assert Preferences.of({"journal_width": "wide"}).journal_width == "wide"
    assert Preferences.of({"journal_width": "huge", "scratchpad_width": 3}) == Preferences()
    manifest = (
        b'{"format": "trameo-workspace", "version": 1, "documents": [{"id": "root"}],'
        b' "workspace": {"id": "%s", "name": "A"%s}}'
    )
    workspace = str(uuid4()).encode()
    for extra, width in ((b"", "narrow"), (b', "default_page_width": "huge"', "narrow")):
        assert parse_manifest(manifest % (workspace, extra)).default_page_width == width


async def _set(client: httpx.AsyncClient, account: Account, workspace: str, width: str) -> Any:
    return await client.put(
        f"/api/v1/workspaces/{workspace}/page-width",
        headers=account.headers,
        json={"width": width},
    )


@pytest.mark.db
async def test_owners_choose_the_default_width(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    created = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Team"})
    assert created.json()["default_page_width"] == "narrow"
    workspace = created.json()["id"]
    editor = await make_account(workspace, "editor")
    assert (await _set(client, editor, workspace, "wide")).status_code == 403
    assert (await _set(client, alice, workspace, "huge")).status_code == 422
    chosen = await _set(client, alice, workspace, "full")
    assert chosen.json()["default_page_width"] == "full"
    listed = await client.get("/api/v1/workspaces", headers=editor.headers)
    [seen] = [w for w in listed.json() if w["id"] == workspace]
    assert seen["default_page_width"] == "full"
    # Also in a personal workspace.
    assert (await _set(client, alice, alice.workspace_id, "wide")).status_code == 200


@pytest.mark.db
async def test_every_new_page_takes_the_width_of_the_workspace(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    services = app.state.services
    created = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Team"})
    workspace = created.json()["id"]
    root_id = root_doc_id(UUID(workspace))

    async def widths() -> dict[str, object]:
        root = await services.load_doc(root_id)
        return {n.title: _width(root, n.id) for n in read_tree(root) if n.kind == "page"}

    async def page(title: str) -> None:
        made = await client.post(
            f"/api/v1/workspaces/{workspace}/pages", headers=admin.headers, json={"title": title}
        )
        assert made.status_code == 201, made.text

    await page("Before")
    assert (await _set(client, admin, workspace, "wide")).status_code == 200
    await page("Api")
    imported = await client.post(
        f"/api/v1/workspaces/{workspace}/imports?source=markdown",
        headers=admin.headers,
        content=zip_bytes({"Imported.md": "Text"}),
    )
    assert (await _wait(client, admin, imported.json()["id"]))["status"] == "done"
    automation = await services.automations.create(
        UUID(workspace),
        UUID(admin.user_id),
        Draft(
            name="New page",
            trigger={"type": "core.manual"},
            steps=[
                {
                    "id": "create",
                    "type": "action",
                    "action": "core.create_page",
                    "config": {"title": "Automation"},
                }
            ],
        ),
    )
    run = await services.automations.start(automation.id, {}, triggered_by=UUID(admin.user_id))
    await services.automations.run_due()
    assert (await services.automations.get_run(run.id)).state == "succeeded"
    base = uuid4()
    root = await services.load_doc(root_id)
    copy: Doc[Any] = Doc()
    copy.apply_update(root.get_update())
    update = add_items(copy, [NewItem(base, "database", "Base")], None)
    await services.hub.apply_server_update(root_id, update, None)
    await services.projector.flush()
    row = await client.post(
        f"/api/v1/databases/{base}/rows", headers=admin.headers, json={"title": "Row"}
    )
    assert row.status_code == 201, row.text
    assert await widths() == {
        "Before": None,
        "Api": "wide",
        "Imported": "wide",
        "Automation": "wide",
        "Row": "wide",
    }

    # A copy of the workspace keeps its setting, and the width of its pages.
    job = await _import(client, admin, await _export_trameo(client, admin, workspace, 5, 0))
    listed = await client.get("/api/v1/workspaces", headers=admin.headers)
    [copied] = [w for w in listed.json() if w["id"] == job["workspace_id"]]
    assert copied["default_page_width"] == "wide"


@pytest.mark.db
async def test_a_saved_page_takes_the_width_of_the_reading_list(
    app: FastAPI, client: httpx.AsyncClient, alice: Account
) -> None:
    async def saved(number: int) -> object:
        made = await client.post(
            "/api/v1/reading-list",
            headers=alice.headers,
            json={"url": f"https://example.org/{number}", "title": "A", "markdown": "Text"},
        )
        assert made.status_code == 201, made.text
        root = await app.state.services.load_doc(alice.root_doc_id)
        return _width(root, UUID(made.json()["id"]))

    async def choose(width: str | None) -> None:
        changed = await client.patch(
            "/api/v1/me",
            headers=alice.headers,
            json={"preferences": {"reading_list_width": width}},
        )
        assert changed.json()["preferences"]["reading_list_width"] == width

    assert await saved(1) is None
    await _set(client, alice, alice.workspace_id, "wide")
    assert await saved(2) == "wide"
    await choose("full")
    assert await saved(3) == "full"
    await choose("narrow")
    assert await saved(4) is None
    await choose(None)
    assert await saved(5) == "wide"
