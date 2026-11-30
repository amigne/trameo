"""Dossiers et tags : lecture du document racine et projection en tables."""

import uuid
from typing import Any

import httpx
import pytest
from pycrdt import Doc, Map, Text

from tests.conftest import Account
from tests.test_documents import eventually_async
from tests.yclient import YClient
from trameo.documents import read_tags, read_tree


def _ids(n: int) -> list[str]:
    return sorted(str(uuid.uuid4()) for _ in range(n))


def test_type_d_element_lu_tel_quel() -> None:
    doc: Doc[Any] = Doc()
    pages = doc.get("pages", type=Map)
    old, folder, future = _ids(3)
    pages[old] = Map({"order": "a0", "title": Text("Ancienne")})
    pages[folder] = Map({"kind": "folder", "order": "a1", "title": Text("Dossier")})
    pages[future] = Map({"kind": "database" * 10, "order": "a2", "title": Text("Base")})
    kinds = {n.title: n.kind for n in read_tree(doc)}
    assert kinds == {"Ancienne": "page", "Dossier": "folder", "Base": ("database" * 10)[:32]}


def test_tags_homonymes_fusionnes_sur_le_plus_petit_identifiant() -> None:
    doc: Doc[Any] = Doc()
    tags = doc.get("tags", type=Map)
    small, big, other = _ids(3)
    tags[big] = Map({"name": "lecture", "color": "red"})
    tags[small] = Map({"name": "  Lecture ", "color": "pas une couleur"})
    tags[other] = Map({"name": "Projet", "color": "blue"})
    tags[str(uuid.uuid4())] = Map({"name": "   "})
    tags["pas-un-uuid"] = Map({"name": "Ignoré"})
    page = str(uuid.uuid4())
    doc.get("pages", type=Map)[page] = Map(
        {
            "order": "a0",
            "title": Text("P"),
            f"tag:{big}": True,
            f"tag:{small}": True,
            f"tag:{other}": False,
            "tag:n'importe": True,
        }
    )
    index = read_tags(doc)
    assert {(t.name, t.color) for t in index.tags} == {("Lecture", "gray"), ("Projet", "blue")}
    [node] = read_tree(doc)
    # `other` vaut False : la page ne le porte pas.
    assert index.resolve(node.tag_ids) == [uuid.UUID(small)]


@pytest.mark.db
async def test_projection_des_dossiers_et_des_tags(
    server_url: str, client: httpx.AsyncClient, alice: Account
) -> None:
    pages_url = f"/api/v1/workspaces/{alice.workspace_id}/pages"
    tags_url = f"/api/v1/workspaces/{alice.workspace_id}/tags"

    async def snapshot() -> dict[str, Any]:
        pages = (await client.get(pages_url, headers=alice.headers)).json()
        tags = (await client.get(tags_url, headers=alice.headers)).json()
        return {"pages": {p["id"]: p for p in pages}, "tags": tags}

    folder, note = str(uuid.uuid4()), str(uuid.uuid4())
    urgent, idee = _ids(2)
    async with YClient(server_url, alice.root_doc_id, headers=alice.headers) as device:
        doc = device.doc
        with doc.transaction():
            doc.get("tags", type=Map)[urgent] = Map({"name": "Urgent", "color": "red"})
            doc.get("tags", type=Map)[idee] = Map({"name": "Idée", "color": "yellow"})
            pages = doc.get("pages", type=Map)
            pages[folder] = Map(
                {"kind": "folder", "parent": None, "order": "b0", "title": Text("Projets")}
            )
            pages[note] = Map(
                {
                    "kind": "page",
                    "parent": folder,
                    "order": "a0",
                    "title": Text("Note"),
                    f"tag:{urgent}": True,
                    f"tag:{idee}": True,
                }
            )

        def ready(s: dict[str, Any]) -> bool:
            p = s["pages"]
            return note in p and sorted(p[note]["tag_ids"]) == sorted([urgent, idee])

        await eventually_async(ready, snapshot)
        state = await snapshot()
        assert state["pages"][folder]["kind"] == "folder"
        assert state["pages"][note]["parent_id"] == folder
        assert [(t["name"], t["color"], t["pages"]) for t in state["tags"]] == [
            ("Idée", "yellow", 1),
            ("Urgent", "red", 1),
        ]

        # Tag retiré, tag supprimé : la projection suit.
        with doc.transaction():
            del doc.get("pages", type=Map)[note][f"tag:{idee}"]
            del doc.get("tags", type=Map)[urgent]
        await eventually_async(
            lambda s: (
                [t["name"] for t in s["tags"]] == ["Idée"] and s["pages"][note]["tag_ids"] == []
            ),
            snapshot,
        )

    # Un dossier n'a pas de contenu à exporter.
    response = await client.get(f"/api/v1/pages/{folder}/markdown", headers=alice.headers)
    assert response.status_code == 404
    info = (await client.get(f"/api/v1/pages/{folder}", headers=alice.headers)).json()
    assert info["kind"] == "folder"


@pytest.mark.db
async def test_tags_d_un_espace_inaccessible(
    client: httpx.AsyncClient, alice: Account, admin: Account
) -> None:
    url = f"/api/v1/workspaces/{alice.workspace_id}/tags"
    response = await client.get(url, headers=admin.headers)
    assert response.status_code == 404
