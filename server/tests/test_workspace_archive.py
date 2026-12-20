"""Trameo archive of a whole workspace (#11, ADR 0034): export, then import elsewhere."""

import io
import json
import zipfile
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import Array, Doc, Map, Text, XmlElement, XmlFragment, XmlText
from sqlalchemy import text

from tests.conftest import Account
from tests.test_import import PNG, _wait, zip_bytes
from trameo.blocks import fragment_to_json
from trameo.documents import read_tags, read_tree
from trameo.jobs.exports import WorkspaceExporter, run_export
from trameo.transfer import ArchiveError
from trameo.transfer.exports import ExportJobs
from trameo.transfer.workspace_archive import (
    FORMAT,
    decode_doc,
    encode_doc,
    mentioned_ids,
    parse_manifest,
    remap,
    unknown_roots,
)
from trameo.workspaces import root_doc_id


def _sample() -> Doc[Any]:
    doc: Doc[Any] = Doc()
    pages = doc.get("pages", type=Map)
    entry: Map[Any] = Map()
    pages["a"] = entry
    entry["title"] = Text()
    entry["title"].insert(0, "Été ", {"bold": True})
    entry["title"].insert(4, "2026")
    entry["order"] = "a0"
    entry["createdAt"] = 1.0
    entry["count"] = 3
    entry["cover"] = {"url": "https://e.org/x.png", "position": 50.0}
    entry["list"] = Array()
    entry["list"].append("x")
    content = doc.get("content", type=XmlFragment)
    paragraph = XmlElement("paragraph", {"textAlign": "center"})
    content.children.append(paragraph)
    run = XmlText()
    paragraph.children.append(run)
    run.insert(0, "commenté", {"comment--a1": {"id": "t1"}, "bold": {}})
    run.insert(len(run), " et lien", {"link": {"href": "/p/x"}})
    content.children.append(XmlElement("unknownBlock", {"data": {"k": [1, 2]}}))
    return doc


def test_documents_are_written_out_without_loss() -> None:
    doc = _sample()
    data = encode_doc(doc)
    assert set(data) == {"pages", "content"}
    # Through JSON, as in the archive.
    again = decode_doc(json.loads(json.dumps(data)))
    assert encode_doc(again) == data
    entry = again.get("pages", type=Map)["a"]
    assert str(entry["title"]) == "Été 2026"
    # Numbers are JavaScript numbers: floats.
    assert entry["createdAt"] == 1.0
    assert isinstance(entry["count"], float)
    # The marks keep their exact name (overlapping comments stay apart).
    paragraph = again.get("content", type=XmlFragment).children[0]
    assert paragraph.children[0].diff()[0] == (
        "commenté",
        {"comment--a1": {"id": "t1"}, "bold": {}},
    )
    blocks = fragment_to_json(again.get("content", type=XmlFragment))["content"]
    assert [b["type"] for b in blocks] == ["paragraph", "unknownBlock"]
    assert blocks[1]["attrs"] == {"data": {"k": [1, 2]}}


def test_own_views_of_database_blocks_are_kept() -> None:
    """#451: the own views of a page's database blocks are a root of the page document."""
    doc: Doc[Any] = Doc()
    block: Map[Any] = Map()
    doc.get("blockViews", type=Map)["blk1"] = block
    view: Map[Any] = Map()
    block["v1"] = view
    view["type"] = "board"
    view["name"] = "Kanban"
    assert unknown_roots(doc) == []
    again = decode_doc(json.loads(json.dumps(encode_doc(doc))))
    assert again.get("blockViews", type=Map).to_py() == {
        "blk1": {"v1": {"type": "board", "name": "Kanban"}}
    }


def test_empty_and_unknown_roots() -> None:
    doc: Doc[Any] = Doc()
    doc.get("content", type=XmlFragment)
    doc.get("whiteboard", type=Map)["x"] = 1
    assert encode_doc(doc) == {}
    assert unknown_roots(doc) == ["whiteboard"]


@pytest.mark.parametrize(
    "data",
    [
        {"nope": {"map": {}}},
        {"pages": {"map": {"a": {"bogus": 1}}}},
        {"pages": {"map": {"a": {"text": "not runs"}}}},
        {"content": {"xml": [{"value": 1}]}},
        {"pages": "x"},
    ],
)
def test_damaged_documents_are_refused(data: dict[str, Any]) -> None:
    with pytest.raises(ArchiveError) as caught:
        decode_doc(data)
    assert caught.value.code == "trameo_archive_invalid"


def test_ids_are_rewritten_everywhere() -> None:
    old, new, other = uuid4(), uuid4(), uuid4()
    value = {
        f"tag:{other}": True,
        str(old).upper(): {"href": f"/p/{old}#x", "list": [str(old), 1.0, None], "o": str(other)},
    }
    assert remap(value, {str(old): str(new)}) == {
        f"tag:{other}": True,
        str(new): {"href": f"/p/{new}#x", "list": [str(new), 1.0, None], "o": str(other)},
    }
    assert mentioned_ids(value) == {old, other}


def test_manifest_checks() -> None:
    good = {
        "format": FORMAT,
        "version": 1,
        "workspace": {"id": str(uuid4()), "name": "Équipe"},
        "documents": [{"id": "root", "kind": "root"}, {"id": str(uuid4()), "kind": "page"}],
        "files": [],
        "people": [{"id": str(uuid4()), "name": "Alice", "email": "a@e.org"}],
    }
    manifest = parse_manifest(json.dumps(good).encode())
    assert manifest.name == "Équipe"
    assert [d.kind for d in manifest.documents] == ["root", "page"]
    for bad, code in (
        (b"not json", "trameo_archive_invalid"),
        (json.dumps({**good, "format": "other"}).encode(), "trameo_archive_invalid"),
        (json.dumps({**good, "version": 99}).encode(), "trameo_archive_newer"),
        (json.dumps({**good, "documents": []}).encode(), "trameo_archive_invalid"),
        (
            json.dumps({**good, "workspace": {"id": "x", "name": ""}}).encode(),
            "trameo_archive_invalid",
        ),
    ):
        with pytest.raises(ArchiveError) as caught:
            parse_manifest(bad)
        assert caught.value.code == code


async def _export_trameo(client: httpx.AsyncClient, account: Account, workspace_id: str) -> bytes:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    response = await client.post(
        f"/api/v1/workspaces/{workspace_id}/exports?format=trameo", headers=account.headers
    )
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["format"] == "trameo"
    # A Markdown export is another export.
    markdown = await client.post(
        f"/api/v1/workspaces/{workspace_id}/exports", headers=account.headers
    )
    assert markdown.json()["id"] != job["id"]
    async with services.engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM procrastinate_jobs WHERE task_name = 'trameo.export_workspace'")
        )
    await run_export(
        ExportJobs(services.engine),
        WorkspaceExporter(services.engine, services.files, services.blocks),
        UUID(job["id"]),
        services.settings.exports_dir,
    )
    listed = await client.get(
        f"/api/v1/workspaces/{workspace_id}/exports?format=trameo", headers=account.headers
    )
    assert [j["id"] for j in listed.json()] == [job["id"]]
    status = listed.json()[0]
    assert status["status"] == "done", status
    assert status["report"]["pages"] == 4
    assert status["report"]["files"] == 1
    archive = await client.get(f"/api/v1/exports/{job['id']}/archive", headers=account.headers)
    assert archive.status_code == 200
    assert ".trameo" in archive.headers["content-disposition"]
    return archive.content


async def _import(client: httpx.AsyncClient, account: Account, data: bytes) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/workspace-imports?name=x.trameo", headers=account.headers, content=data
    )
    assert response.status_code == 202, response.text
    job = await _wait(client, account, response.json()["id"])
    assert job["status"] == "done", job
    return job


@pytest.mark.db
async def test_export_then_import_as_a_new_workspace(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    created = await client.post(
        "/api/v1/workspaces", headers=alice.headers, json={"name": "Équipe"}
    )
    workspace = created.json()["id"]
    vault = zip_bytes(
        {
            "Coffre/Accueil.md": "---\ntags: [projet]\nicon: 🏠\n---\n"
            "Voir [[Idées]] et ![[photo.png]]",
            "Coffre/Notes/Idées.md": "Retour vers [[Accueil]].",
            "Coffre/Projet.md": "Le projet.",
            "Coffre/Projet/Tâche.md": "Une tâche.",
            "Coffre/photo.png": PNG,
        }
    )
    imported = await client.post(
        f"/api/v1/workspaces/{workspace}/imports?source=obsidian",
        headers=alice.headers,
        content=vault,
    )
    assert (await _wait(client, alice, imported.json()["id"]))["status"] == "done"
    await make_account(workspace, "editor")

    data = await _export_trameo(client, alice, workspace)
    archive = zipfile.ZipFile(io.BytesIO(data))
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["format"] == FORMAT
    assert manifest["workspace"]["name"] == "Équipe"
    assert len(manifest["people"]) == 2
    assert "documents/root.json" in archive.namelist()
    (photo,) = manifest["files"]
    assert archive.read(f"files/{photo['id']}") == PNG

    source_root = (await services.store.load(root_doc_id(UUID(workspace)))).doc
    source_ids = {n.id for n in read_tree(source_root)}
    copies = []
    # Twice on the same instance: every id is new each time.
    for _ in range(2):
        job = await _import(client, alice, data)
        assert job["source"] == "trameo"
        assert job["report"]["pages"] == 4
        assert job["report"]["files"] == 1
        assert job["report"]["warnings"] == []
        # Alice is found again by her address; the editor too, but not as a member.
        assert len(job["report"]["people_found"]) == 2
        assert job["report"]["people_missing"] == []
        copies.append(job["workspace_id"])
    assert len(set(copies)) == 2
    assert workspace not in copies

    listed = await client.get("/api/v1/workspaces", headers=alice.headers)
    mine = {w["id"]: w for w in listed.json()}
    copy = copies[0]
    assert mine[copy]["name"] == "Équipe"
    assert mine[copy]["role"] == "owner"
    members = await client.get(f"/api/v1/workspaces/{copy}/members", headers=alice.headers)
    assert len(members.json()) == 1

    root = (await services.store.load(root_doc_id(UUID(copy)))).doc
    tree = {n.title: n for n in read_tree(root)}
    assert not source_ids & {n.id for n in tree.values()}
    assert tree["Tâche"].parent_id == tree["Projet"].id
    assert tree["Accueil"].icon == "🏠"
    assert [t.name for t in read_tags(root).tags] == ["projet"]
    page = (await services.store.load(str(tree["Accueil"].id))).doc
    content = fragment_to_json(page.get("content", type=XmlFragment))
    flat = json.dumps(content)
    assert str(tree["Idées"].id) in flat
    (image,) = [n for n in content["content"] if n["type"] == "image"]
    file_id = image["attrs"]["fileId"]
    assert file_id != photo["id"]
    found = await services.files.get(UUID(file_id))
    assert found is not None
    assert str(found.workspace_id) == copy
    pages = await client.get(f"/api/v1/workspaces/{copy}/pages", headers=alice.headers)
    assert {p["title"] for p in pages.json()} >= {"Accueil", "Idées", "Projet", "Tâche"}


@pytest.mark.db
async def test_import_refuses_what_is_not_a_trameo_archive(
    client: httpx.AsyncClient, alice: Account
) -> None:
    before = await client.get("/api/v1/workspaces", headers=alice.headers)
    for data in (zip_bytes({"Note.md": "# Note"}), b"not a zip at all"):
        response = await client.post(
            "/api/v1/workspace-imports", headers=alice.headers, content=data
        )
        assert response.status_code == 400, response.text
        assert response.json()["code"] in ("trameo_archive_invalid", "archive_unreadable")
    newer = zip_bytes({"manifest.json": json.dumps({"format": FORMAT, "version": 99})})
    response = await client.post("/api/v1/workspace-imports", headers=alice.headers, content=newer)
    assert response.json()["code"] == "trameo_archive_newer"
    # Nothing was created.
    after = await client.get("/api/v1/workspaces", headers=alice.headers)
    assert after.json() == before.json()


@pytest.mark.db
async def test_an_import_does_not_tell_which_addresses_have_an_account(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    """#465: only the importer and the accounts sharing a workspace with them are found."""
    created = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "S"})
    colleague = await make_account(created.json()["id"], "editor")
    stranger = await make_account()
    emails = [alice.email, colleague.email, stranger.email]
    emails += [f"made-up-{i}@exemple.fr" for i in range(5)]
    manifest = {
        "format": FORMAT,
        "version": 1,
        "workspace": {"id": str(uuid4()), "name": "Probe"},
        "documents": [{"id": "root", "kind": "root"}],
        "people": [{"id": str(uuid4()), "name": "", "email": e} for e in emails],
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as forged:
        forged.writestr("manifest.json", json.dumps(manifest))
        forged.writestr("documents/root.json", json.dumps(encode_doc(Doc())))
    job = await _import(client, alice, out.getvalue())
    assert sorted(job["report"]["people_found"]) == sorted([alice.email, colleague.email])
    assert stranger.email in job["report"]["people_missing"]
