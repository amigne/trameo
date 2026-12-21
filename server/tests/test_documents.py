"""Page tree: reading the root document, cycles, projection into a table."""

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text, XmlFragment
from sqlalchemy import func, select

from tests.conftest import Account
from tests.yclient import YClient
from trameo.api.bootstrap import Services, prepare_instance
from trameo.documents import PageNode, effective_parents, initial_workspace, read_tree
from trameo.documents.tree import MAX_ICON
from trameo.sync.models import DocUpdate


def node(page_id: uuid.UUID, parent: uuid.UUID | None = None) -> PageNode:
    return PageNode(page_id, parent, "a0", "", None, None)


def ids(n: int) -> list[uuid.UUID]:
    return sorted((uuid.uuid4() for _ in range(n)), key=str)


def test_missing_parent_brought_back_to_the_root() -> None:
    a, ghost = ids(2)
    assert effective_parents([node(a, ghost)]) == {a: None}


def test_cycle_broken_on_the_smallest_id() -> None:
    a, b, c, d = ids(4)
    # a → b → c → a forment un cycle ; d est sous c.
    parents = effective_parents([node(a, b), node(b, c), node(c, a), node(d, c)])
    assert parents == {a: None, b: c, c: a, d: c}


def test_self_parent_is_a_cycle() -> None:
    (a,) = ids(1)
    assert effective_parents([node(a, a)]) == {a: None}


def test_reading_ignores_malformed_entries() -> None:
    doc: Doc[Any] = Doc()
    pages = doc.get("pages", type=Map)
    good = uuid.uuid4()
    pages[str(good)] = Map({"parent": "pas-un-uuid", "order": "a0", "title": Text("Ok")})
    pages["pas-un-uuid"] = Map({"order": "a1"})
    pages[str(uuid.uuid4())] = "pas une carte"
    pages[str(uuid.uuid4())] = Map({"order": 3, "title": "pas un Text", "icon": "x" * 100})
    nodes = {n.title: n for n in read_tree(doc)}
    assert set(nodes) == {"Ok", ""}
    assert nodes["Ok"].id == good
    assert nodes["Ok"].parent_id is None
    assert nodes[""].order == ""
    assert nodes[""].icon == "x" * MAX_ICON


def test_initial_state_is_readable() -> None:
    page_id, tree_update, page_update = initial_workspace(now_ms=1_700_000_000_000)
    root: Doc[Any] = Doc()
    root.apply_update(tree_update)
    [welcome] = read_tree(root)
    assert welcome.id == page_id
    assert welcome.title == "Welcome"
    assert welcome.parent_id is None
    page: Doc[Any] = Doc()
    page.apply_update(page_update)
    content = str(page.get("content", type=XmlFragment))
    assert content.startswith("<paragraph>Trameo saves")
    assert '<callout tone="tip">' in content
    assert '<taskItem checked="true"><paragraph>Open this page' in content


# --- With the database ------------------------------------------------------


@pytest.mark.db
async def test_personal_workspace_and_welcome_page(
    client: httpx.AsyncClient, alice: Account
) -> None:
    [workspace] = (await client.get("/api/v1/workspaces", headers=alice.headers)).json()
    assert workspace["name"] == "Testeur's workspace"
    assert workspace["personal"] is True
    assert workspace["role"] == "owner"
    assert workspace["root_doc_id"] == f"space-{workspace['id']}"
    pages = (
        await client.get(f"/api/v1/workspaces/{workspace['id']}/pages", headers=alice.headers)
    ).json()
    assert [p["title"] for p in pages if p["parent_id"] is None][:1] == ["Welcome"]


@pytest.mark.db
async def count_updates(services: Services, doc_id: str) -> int:
    async with services.engine.connect() as conn:
        result = await conn.execute(
            select(func.count()).select_from(DocUpdate).where(DocUpdate.doc_id == doc_id)
        )
        return int(result.scalar_one())


async def test_idempotent_initialization(app: FastAPI, alice: Account) -> None:
    services: Services = app.state.services
    before = await services.workspaces.list_all()
    root = before[-1].root_doc_id
    roots_before = await count_updates(services, root)
    await prepare_instance(services)
    await prepare_instance(services)
    assert await services.workspaces.list_all() == before
    assert await count_updates(services, root) == roots_before
    # Accounts exist: no more setup code.
    assert await services.identity.issue_setup_code() is None


@pytest.mark.db
async def test_unknown_workspace(client: httpx.AsyncClient, alice: Account) -> None:
    response = await client.get(f"/api/v1/workspaces/{uuid.uuid4()}/pages", headers=alice.headers)
    assert response.status_code == 404


@pytest.mark.db
async def test_the_projection_follows_the_root_document(
    server_url: str, client: httpx.AsyncClient, alice: Account
) -> None:
    url = f"/api/v1/workspaces/{alice.workspace_id}/pages"

    async def projected() -> dict[str, dict[str, Any]]:
        return {p["id"]: p for p in (await client.get(url, headers=alice.headers)).json()}

    parent, child = str(uuid.uuid4()), str(uuid.uuid4())
    async with YClient(server_url, alice.root_doc_id, headers=alice.headers) as device:
        pages = device.doc.get("pages", type=Map)
        with device.doc.transaction():
            pages[parent] = Map(
                {"parent": None, "order": "b0", "title": Text("Projet"), "trashedAt": None}
            )
            pages[child] = Map(
                {"parent": parent, "order": "a0", "title": Text("Tâches"), "trashedAt": None}
            )
        await eventually_async(lambda p: child in p and p[child]["parent_id"] == parent, projected)

        # Title changed character by character, then moved to the trash.
        title = pages[child]["title"]
        title.insert(len(title), " urgentes")
        pages[parent]["trashedAt"] = 1_700_000_000_000.0
        await eventually_async(
            lambda p: (
                p[child]["title"] == "Tâches urgentes" and p[parent]["trashed_at"] is not None
            ),
            projected,
        )

        # Deleted for good: the page leaves the projection.
        del pages[child]
        await eventually_async(lambda p: child not in p, projected)


async def eventually_async(predicate: Any, fetch: Any, attempts: int = 100) -> None:
    last = None
    for _ in range(attempts):
        last = await fetch()
        if predicate(last):
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"condition jamais atteinte : {last}")


@pytest.mark.db
async def test_content_without_workspace_is_reserved_at_startup(
    app: FastAPI, alice: Account
) -> None:
    from trameo.documents import PageClaim

    services: Services = app.state.services
    orphan = uuid.uuid4()
    await services.store.append(str(orphan), Doc().get_update())
    assert await services.documents.page_owner(orphan) is None
    await prepare_instance(services)
    assert await services.documents.page_owner(orphan) == PageClaim(None)
    # No workspace can take it any more.
    await services.documents.replace_tree(uuid.UUID(alice.workspace_id), [node(orphan)])
    assert await services.documents.get_page(orphan) is None
