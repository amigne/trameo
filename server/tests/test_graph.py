"""Graph of a workspace (#105): its items and the links between them, from the `pages`,
`page_tags` and `page_links` projections (ADR 0056)."""

from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pycrdt import Doc, Map

from tests.conftest import Account, MakeAccount
from tests.test_page_links import _page_doc, _page_link, _paragraph, _text, _write
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.properties import write_database
from trameo.documents.tree import NewItem, add_items
from trameo.workspaces import root_doc_id


async def _settle(app: FastAPI, *workspaces: str) -> None:
    """Waits for the projections. Pages written before they reached the tree are read by
    the catch-ups, of the workspaces written only (#561)."""
    services = app.state.services
    await services.projector.flush()
    await services.indexer.flush()
    await services.link_projector.flush()
    for workspace in workspaces:
        await services.indexer.catch_up(UUID(workspace))
    await services.indexer.flush()
    for workspace in workspaces:
        await services.link_projector.catch_up(UUID(workspace))
    await services.link_projector.flush()


async def _graph(client: httpx.AsyncClient, account: Account, workspace: str) -> dict[str, Any]:
    response = await client.get(f"/api/v1/workspaces/{workspace}/graph", headers=account.headers)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_graph_of_a_workspace(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    services = app.state.services
    services.link_projector.delay = 0.05
    bob = await make_account()
    carol = await make_account()
    created = await client.post("/api/v1/workspaces", headers=bob.headers, json={"name": "Équipe"})
    assert created.status_code == 201, created.text
    workspace = created.json()["id"]
    dave = await make_account(workspace, "viewer")

    folder, a, b, alone, trashed, under, template, base, row = (uuid4() for _ in range(9))
    elsewhere = uuid4()
    root: Doc[Any] = Doc()
    add_items(
        root,
        [
            NewItem(folder, "folder", "Dossier"),
            NewItem(a, "page", "Alpha", parent_id=folder, icon="🅰", tags=("Urgent", "Lire")),
            NewItem(
                b,
                "page",
                "Beta",
                properties=(PlannedValue("Voir", "relation", [str(a)]),),
            ),
            NewItem(alone, "page", "Seule"),
            NewItem(trashed, "page", "Corbeille"),
            NewItem(under, "page", "Sous la corbeille", parent_id=trashed),
            NewItem(template, "page", "Modèle", template=True),
            NewItem(base, "database", "Tâches"),
            NewItem(row, "page", "Écrire", parent_id=base),
        ],
        None,
    )
    root.get("pages", type=Map)[str(trashed)]["trashedAt"] = 1.0
    await _write(app, root_doc_id(UUID(workspace)), root)
    # Carol's page links to Bob's: another workspace, never given.
    other: Doc[Any] = Doc()
    add_items(other, [NewItem(elsewhere, "page", "Ailleurs")], None)
    await _write(app, carol.root_doc_id, other)
    await _write(app, str(elsewhere), _page_doc(_paragraph(_page_link(a, "Alpha"))))

    # Alpha links to Beta twice, to itself, to the trash and to Carol's page.
    await _write(
        app,
        str(a),
        _page_doc(
            _paragraph(_text("Voir "), _page_link(b, "Beta")),
            _paragraph(_text("et encore "), _text("Beta", f"/p/{b}")),
            _paragraph(_page_link(a, "Alpha"), _page_link(trashed, "Corbeille")),
            _paragraph(_page_link(elsewhere, "Ailleurs")),
        ),
    )
    await _write(app, str(b), _page_doc(_paragraph(_text("Retour à "), _page_link(a, "Alpha"))))
    # Links from the trash and from a template are left out.
    await _write(app, str(under), _page_doc(_paragraph(_page_link(b, "Beta"))))
    await _write(app, str(template), _page_doc(_paragraph(_page_link(b, "Beta"))))
    db: Doc[Any] = Doc()
    write_database(
        db,
        [PlannedColumn("Projet", "relation")],
        [(row, [PlannedValue("Projet", "relation", [str(alone)])])],
    )
    await _write(app, str(base), db)
    await _settle(app, workspace, carol.workspace_id)

    graph = await _graph(client, bob, workspace)
    tags = (await client.get(f"/api/v1/workspaces/{workspace}/tags", headers=bob.headers)).json()
    tag_ids = sorted(t["id"] for t in tags)
    assert len(tag_ids) == 2

    nodes = {UUID(n["id"]): n for n in graph["nodes"]}
    # Every item outside the trash, linked or not, folders included; no template.
    assert set(nodes) == {folder, a, b, alone, base, row}
    assert nodes[a] == {
        "id": str(a),
        "title": "Alpha",
        "icon": "🅰",
        "kind": "page",
        "parent_id": str(folder),
        "tags": tag_ids,
    }
    assert nodes[folder]["kind"] == "folder"
    assert nodes[folder]["parent_id"] is None
    assert nodes[base]["kind"] == "database"
    assert nodes[row]["parent_id"] == str(base)
    assert nodes[alone]["tags"] == []

    edges = {(UUID(e["source"]), UUID(e["target"]), e["kind"]) for e in graph["edges"]}
    # Once per pair and kind; no link to itself, the trash or another workspace.
    assert len(edges) == len(graph["edges"])
    assert edges == {
        (a, b, "content"),
        (b, a, "content"),
        (b, a, "relation"),
        (row, alone, "relation"),
    }

    # A viewer reads it too.
    assert await _graph(client, dave, workspace) == graph

    # Carol's graph does not give Bob's pages, nor the link to them.
    carols = await _graph(client, carol, carol.workspace_id)
    carol_ids = {n["id"] for n in carols["nodes"]}
    assert str(elsewhere) in carol_ids
    assert not carol_ids & {str(i) for i in nodes}
    assert carols["edges"] == []

    # Someone outside the workspace, or an unknown workspace: as if it did not exist.
    response = await client.get(f"/api/v1/workspaces/{workspace}/graph", headers=carol.headers)
    assert response.status_code == 404
    response = await client.get(f"/api/v1/workspaces/{uuid4()}/graph", headers=bob.headers)
    assert response.status_code == 404


async def test_a_large_graph_keeps_its_most_linked_items(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount, monkeypatch: Any
) -> None:
    """#459: beyond the bound, the most linked items and the links between them."""
    from trameo.links import service as links

    monkeypatch.setattr(links, "MAX_GRAPH_NODES", 3)
    app.state.services.link_projector.delay = 0.05
    bob = await make_account()
    hub, a, b, lone1, lone2 = (uuid4() for _ in range(5))
    root: Doc[Any] = Doc()
    add_items(
        root,
        [
            NewItem(lone1, "page", "Seule 1"),
            NewItem(hub, "page", "Accueil"),
            NewItem(lone2, "page", "Seule 2"),
            NewItem(a, "page", "A"),
            NewItem(b, "page", "B"),
        ],
        None,
    )
    await _write(app, bob.root_doc_id, root)
    await _write(app, str(a), _page_doc(_paragraph(_page_link(hub, "Accueil"))))
    await _write(app, str(b), _page_doc(_paragraph(_page_link(hub, "x"), _page_link(a, "A"))))
    await _settle(app, bob.workspace_id)
    graph = await _graph(client, bob, bob.workspace_id)
    assert graph["truncated"] is True
    assert {n["title"] for n in graph["nodes"]} == {"Accueil", "A", "B"}
    assert len(graph["edges"]) == 3
    monkeypatch.setattr(links, "MAX_GRAPH_NODES", 2000)
    assert (await _graph(client, bob, bob.workspace_id))["truncated"] is False
