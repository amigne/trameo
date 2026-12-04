"""Full-text search (ADR 0021): text read from the documents, index and query."""

from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pycrdt import Doc, Map, XmlFragment

from tests.conftest import Account
from trameo.blocks import BlockRegistry, installed_modules, write_fragment
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.properties import write_database
from trameo.documents.search_text import body_text, root_props, row_props
from trameo.documents.tree import CONTENT, NewItem, add_items
from trameo.search.service import MARK_END, MARK_START, prefix_tsquery, query_words

REGISTRY = BlockRegistry(installed_modules())


def _paragraphs(*texts: str) -> dict[str, Any]:
    return {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": t}]} for t in texts],
    }


def _page_doc(*texts: str) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    write_fragment(doc.get(CONTENT, type=XmlFragment), _paragraphs(*texts))
    return doc


def test_query_words_cannot_break_the_tsquery() -> None:
    assert query_words("Réunion d'été & (budget) | !x:*") == ["réunion", "d", "été", "budget", "x"]
    assert prefix_tsquery(["réunion", "bud"]) == "réunion & bud:*"
    assert prefix_tsquery([]) == ""


def test_text_of_content_properties_tags_and_rows() -> None:
    assert body_text(_page_doc("Premier", "Second"), REGISTRY) == "Premier\nSecond"

    root: Doc[Any] = Doc()
    page, template, base, row = uuid4(), uuid4(), uuid4(), uuid4()
    add_items(
        root,
        [
            NewItem(
                page,
                "page",
                "P",
                tags=("Voyage",),
                properties=(
                    PlannedValue("Lieu", "text", "Lisbonne"),
                    PlannedValue("Fait", "checkbox", True),
                ),
            ),
            NewItem(template, "page", "Modèle", template=True, aliases=("Gabarit",)),
            NewItem(base, "database", "Livres"),
            NewItem(row, "page", "Dune", parent_id=base),
        ],
        None,
    )
    props = root_props(root, {})
    assert props[page].props == "Lisbonne Voyage"
    assert not props[page].template
    assert props[template].template
    # Other names of a page (#4) are searched with its properties.
    assert props[template].props == "Gabarit"

    db: Doc[Any] = Doc()
    write_database(
        db,
        [PlannedColumn("Statut", "select", (("À lire", "gray"),)), PlannedColumn("Auteur", "text")],
        [
            (
                row,
                [
                    PlannedValue("Statut", "select", "À lire"),
                    PlannedValue("Auteur", "text", "Frank Herbert"),
                ],
            )
        ],
    )
    assert row_props(db, {}) == {row: "À lire Frank Herbert"}
    assert row_props(_page_doc("x"), {}) == {}


async def _write(app: FastAPI, doc_id: str, doc: Doc[Any]) -> None:
    await app.state.services.hub.apply_server_update(doc_id, doc.get_update())


async def _settle(app: FastAPI) -> None:
    services = app.state.services
    await services.projector.flush()
    await services.indexer.flush()
    # Rows written before their pages reached the tree are read again by the catch-up.
    await services.indexer.catch_up()
    await services.indexer.flush()


async def _search(client: httpx.AsyncClient, account: Account, q: str) -> list[dict[str, Any]]:
    response = await client.get(
        "/api/v1/search",
        params={"q": q, "workspace_id": account.workspace_id},
        headers=account.headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mark_start"] == MARK_START
    return list(body["hits"])


def _titles(hits: list[dict[str, Any]]) -> list[str]:
    return [h["title"] for h in hits]


async def test_search_pages_of_a_workspace(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    app.state.services.indexer.delay = 0.05
    root: Doc[Any] = Doc()
    notes, trip, trashed, template, base, row = (uuid4() for _ in range(6))
    add_items(
        root,
        [
            NewItem(notes, "page", "Compte rendu zorglub"),
            NewItem(
                trip,
                "page",
                "Escapade",
                tags=("Quokkaland",),
                properties=(PlannedValue("Ville", "text", "Valparaiso"),),
            ),
            NewItem(trashed, "page", "Brouillon zorglub"),
            NewItem(template, "page", "Modèle zorglub", template=True),
            NewItem(base, "database", "Bibliothèque"),
            NewItem(row, "page", "Dune", parent_id=base),
        ],
        None,
    )
    root.get("pages", type=Map)[str(trashed)]["trashedAt"] = 1.0
    await _write(app, admin.root_doc_id, root)
    await _write(
        app,
        str(notes),
        _page_doc("Les maisons de l'été dernier", "Un budget prévisionnel détaillé."),
    )
    await _write(app, str(trashed), _page_doc("zorglub"))
    db: Doc[Any] = Doc()
    write_database(
        db,
        [PlannedColumn("Auteur", "text")],
        [(row, [PlannedValue("Auteur", "text", "Frank Herbertovitch")])],
    )
    await _write(app, str(base), db)
    await _settle(app)

    # Title, with word starts and without accents; trash and templates left out.
    assert _titles(await _search(client, admin, "zorg")) == ["Compte rendu zorglub"]
    # Content: stemming (singular finds plural), accents, several words.
    hits = await _search(client, admin, "maison ete")
    assert _titles(hits) == ["Compte rendu zorglub"]
    assert f"{MARK_START}maisons{MARK_END}" in hits[0]["snippet"]
    assert _titles(await _search(client, admin, "budget previsionnel")) == ["Compte rendu zorglub"]
    # Properties and tags of a page, values of a database row.
    assert _titles(await _search(client, admin, "valparaiso")) == ["Escapade"]
    assert _titles(await _search(client, admin, "quokkaland")) == ["Escapade"]
    assert _titles(await _search(client, admin, "herbertovitch")) == ["Dune"]
    # Approximate title.
    assert "Bibliothèque" in _titles(await _search(client, admin, "bibliotheqe"))
    # Nothing to search.
    assert await _search(client, admin, "  ! ") == []

    # Another account does not see these pages, even when naming the workspace.
    assert await _search(client, alice, "zorglub") == []
    response = await client.get(
        "/api/v1/search",
        params={"q": "zorglub", "workspace_id": admin.workspace_id},
        headers=alice.headers,
    )
    assert response.json()["hits"] == []


async def test_index_follows_edits(app: FastAPI, client: httpx.AsyncClient, admin: Account) -> None:
    app.state.services.indexer.delay = 0.05
    page = uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(page, "page", "Carnet")], None)
    await _write(app, admin.root_doc_id, root)
    await _settle(app)
    # A page never edited is indexed by the catch-up (empty content).
    assert UUID(str(page)) not in set(await app.state.services.search.unindexed())

    content = _page_doc("ornithorynque")
    await _write(app, str(page), content)
    await _settle(app)
    assert _titles(await _search(client, admin, "ornithorynque")) == ["Carnet"]

    # Replaced text: the old word is gone.
    with content.transaction():
        fragment = content.get(CONTENT, type=XmlFragment)
        del fragment.children[0]
        write_fragment(fragment, _paragraphs("pangolin"))
    await app.state.services.hub.apply_server_update(str(page), content.get_update())
    await _settle(app)
    assert await _search(client, admin, "ornithorynque") == []
    assert _titles(await _search(client, admin, "pangolin")) == ["Carnet"]
