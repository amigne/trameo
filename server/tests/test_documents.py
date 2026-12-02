"""Arborescence des pages : lecture du document racine, cycles, projection en table."""

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text, XmlFragment

from tests.conftest import Account
from tests.yclient import YClient
from trameo.api.bootstrap import Services, prepare_instance
from trameo.documents import PageNode, effective_parents, initial_workspace, read_tree


def node(page_id: uuid.UUID, parent: uuid.UUID | None = None) -> PageNode:
    return PageNode(page_id, parent, "a0", "", None, None)


def ids(n: int) -> list[uuid.UUID]:
    return sorted((uuid.uuid4() for _ in range(n)), key=str)


def test_parent_absent_ramene_a_la_racine() -> None:
    a, ghost = ids(2)
    assert effective_parents([node(a, ghost)]) == {a: None}


def test_cycle_casse_sur_le_plus_petit_identifiant() -> None:
    a, b, c, d = ids(4)
    # a → b → c → a forment un cycle ; d est sous c.
    parents = effective_parents([node(a, b), node(b, c), node(c, a), node(d, c)])
    assert parents == {a: None, b: c, c: a, d: c}


def test_auto_parent_est_un_cycle() -> None:
    (a,) = ids(1)
    assert effective_parents([node(a, a)]) == {a: None}


def test_lecture_ignore_les_entrees_mal_formees() -> None:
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
    assert nodes[""].icon == "x" * 32


def test_etat_initial_lisible() -> None:
    page_id, tree_update, page_update = initial_workspace(now_ms=1_700_000_000_000)
    root: Doc[Any] = Doc()
    root.apply_update(tree_update)
    [welcome] = read_tree(root)
    assert welcome.id == page_id
    assert welcome.title == "Bienvenue"
    assert welcome.parent_id is None
    page: Doc[Any] = Doc()
    page.apply_update(page_update)
    content = str(page.get("content", type=XmlFragment))
    assert content.startswith("<paragraph>Trameo enregistre")
    assert '<callout tone="tip">' in content
    assert '<taskItem checked="true"><paragraph>Ouvrir cette page' in content


# --- Avec la base -----------------------------------------------------------


@pytest.mark.db
async def test_espace_personnel_et_page_d_accueil(
    client: httpx.AsyncClient, alice: Account
) -> None:
    [workspace] = (await client.get("/api/v1/workspaces", headers=alice.headers)).json()
    assert workspace["name"] == "Espace de Testeur"
    assert workspace["personal"] is True
    assert workspace["role"] == "owner"
    assert workspace["root_doc_id"] == f"space-{workspace['id']}"
    pages = (
        await client.get(f"/api/v1/workspaces/{workspace['id']}/pages", headers=alice.headers)
    ).json()
    assert [p["title"] for p in pages if p["parent_id"] is None][:1] == ["Bienvenue"]


@pytest.mark.db
async def test_initialisation_idempotente(app: FastAPI, alice: Account) -> None:
    services: Services = app.state.services
    before = await services.workspaces.list_all()
    root = before[-1].root_doc_id
    roots_before = await services.store.count_updates(root)
    await prepare_instance(services)
    await prepare_instance(services)
    assert await services.workspaces.list_all() == before
    assert await services.store.count_updates(root) == roots_before
    # Des comptes existent : plus de code de configuration.
    assert await services.identity.issue_setup_code() is None


@pytest.mark.db
async def test_espace_inconnu(client: httpx.AsyncClient, alice: Account) -> None:
    response = await client.get(f"/api/v1/workspaces/{uuid.uuid4()}/pages", headers=alice.headers)
    assert response.status_code == 404


@pytest.mark.db
async def test_la_projection_suit_le_document_racine(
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

        # Titre modifié caractère par caractère, puis mise à la corbeille.
        title = pages[child]["title"]
        title.insert(len(title), " urgentes")
        pages[parent]["trashedAt"] = 1_700_000_000_000.0
        await eventually_async(
            lambda p: (
                p[child]["title"] == "Tâches urgentes" and p[parent]["trashed_at"] is not None
            ),
            projected,
        )

        # Suppression définitive : la page disparaît de la projection.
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
