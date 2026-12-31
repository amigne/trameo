"""Trameo archive of a whole workspace (#11, ADR 0034): export, then import elsewhere."""

import io
import json
import time
import zipfile
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import Array, Doc, Map, StickyIndex, Text, XmlElement, XmlFragment, XmlText
from sqlalchemy import text

from tests.conftest import Account
from tests.test_import import PNG, _wait, zip_bytes
from trameo.blocks import fragment_to_json
from trameo.comments import comments_doc_id, read_threads
from trameo.documents import NewItem, add_items, read_tags, read_tree
from trameo.jobs.exports import WorkspaceExporter, run_export
from trameo.transfer import ArchiveError
from trameo.transfer.exports import ExportJobs
from trameo.transfer.workspace_archive import (
    FORMAT,
    decode_doc,
    decode_state,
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


async def _export_trameo(
    client: httpx.AsyncClient, account: Account, workspace_id: str, pages: int = 4, files: int = 1
) -> bytes:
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
    assert status["report"]["pages"] == pages
    assert status["report"]["files"] == files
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


def _clock(doc: Doc[Any], client: int) -> int:
    """The clock of the next item of a client, read in a state vector of one client."""
    values, value, shift = [], 0, 0
    for byte in doc.get_state():
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            values.append(value)
            value = shift = 0
    assert values[:2] == [1, client]
    return values[2]


def _mention(account: Account) -> dict[str, Any]:
    return {"type": "mention", "attrs": {"userId": account.user_id, "label": "Alice"}}


@pytest.mark.db
async def test_comments_are_carried(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    """#1237: comments come with their pages, authors, dates, state and passages."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    created = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "C"})
    workspace = UUID(created.json()["id"])
    colleague = await make_account(str(workspace), "editor")
    page, bare = uuid4(), uuid4()
    root = (await services.store.load(root_doc_id(workspace))).doc
    update = add_items(root, [NewItem(page, "page", "A"), NewItem(bare, "page", "B")], None)
    await services.hub.apply_server_update(root_doc_id(workspace), update, UUID(alice.user_id))
    # A page typed by one device: the letters of its text are the items of this client.
    typed: Doc[Any] = Doc(client_id=77)
    paragraph = XmlElement("paragraph", {})
    typed.get("content", type=XmlFragment).children.append(paragraph)
    run = XmlText()
    paragraph.children.append(run)
    clock = _clock(typed, 77)
    run.insert(0, f"See /p/{page} and the passage")
    # A mention of the page's own id, which the import changes in place.
    paragraph.attributes["ref"] = str(bare)
    await services.hub.apply_server_update(str(page), typed.get_update(), UUID(alice.user_id))

    def place(offset: int) -> dict[str, Any]:
        return {"type": None, "tname": None, "item": {"client": 77, "clock": clock + offset}}

    now = time.time() * 1000
    body = {"type": "doc", "content": [{"type": "paragraph", "content": [_mention(alice)]}]}
    comments: Doc[Any] = Doc()
    comments.get("threads", type=Map)["t1"] = {
        "createdAt": now,
        "createdBy": colleague.user_id,
        "anchor": {"start": place(45), "end": place(52), "quote": "the passage"},
        "resolvedAt": now,
        "resolvedBy": alice.user_id,
    }
    comments.get("comments", type=Map)["c1"] = {
        "thread": "t1",
        "author": colleague.user_id,
        "createdAt": now,
        "body": body,
    }
    # Not written by a device: left out.
    comments.get("comments", type=Map)["c2"] = {"thread": "t1", "author": "x"}
    await services.hub.apply_server_update(
        comments_doc_id(page), comments.get_update(), UUID(colleague.user_id)
    )
    data = await _export_trameo(client, alice, str(workspace), pages=2, files=0)
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert f"comments/{page}.json" in names
    assert f"states/{page}" in names
    assert not [n for n in names if str(bare) in n and n.startswith(("comments", "states"))]

    made = []
    for _ in range(2):
        job = await _import(client, alice, data)
        assert job["report"]["warnings"] == []
        copy = (await services.store.load(root_doc_id(UUID(job["workspace_id"])))).doc
        tree = {n.title: n.id for n in read_tree(copy)}
        stored = (await services.store.load(comments_doc_id(tree["A"]))).doc
        [thread] = read_threads(stored)
        assert thread.created_by == colleague.user_id
        assert thread.resolved_by == alice.user_id
        assert thread.resolved_at_ms == now
        [comment] = thread.comments
        assert comment.author == colleague.user_id
        assert comment.created_at_ms == now
        assert comment.body == body
        assert thread.anchor is not None
        assert thread.anchor.quote == "the passage"
        doc = (await services.store.load(str(tree["A"]))).doc
        # The place still points at the same letters, in the page whose ids changed.
        with doc.transaction() as txn:
            for position, index in ((thread.anchor.start, 45), (thread.anchor.end, 52)):
                item = {k: int(v) for k, v in position["item"].items()}
                assert StickyIndex.from_json({**position, "item": item}).get_index(txn) == index
        assert dict(doc.get("content", type=XmlFragment).children[0].attributes) == {
            "ref": str(tree["B"])
        }
        made += [thread.id, comment.id]
    assert len(set(made)) == 4
    assert not {"t1", "c1"} & set(made)
    async with services.engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT count(*) FROM comment_index WHERE comment_id = ANY(:ids)"), {"ids": made}
        )
        assert rows.scalar_one() == 2
        # An import tells nobody of comments that are not new.
        told = await conn.execute(
            text("SELECT count(*) FROM notifications WHERE payload->>'comment_id' = ANY(:ids)"),
            {"ids": made},
        )
        assert told.scalar_one() == 0


def test_a_state_that_says_something_else_is_not_taken() -> None:
    """#1237: an archive is untrusted: the Yjs state must hold what the JSON says."""
    doc = _sample()
    data = json.loads(json.dumps(encode_doc(doc)))
    same = decode_state(doc.get_update(), data)
    assert same is not None
    assert encode_doc(same) == data
    before = doc.get_state()
    doc.get("pages", type=Map)["b"] = 1.0
    assert decode_state(doc.get_update(), data) is None
    # What waits for changes the archive does not have, another top-level type, and noise.
    assert decode_state(doc.get_update(before), data) is None
    odd = _sample()
    odd.get("whiteboard", type=Map)["x"] = 1
    assert decode_state(odd.get_update(), data) is None
    assert decode_state(b"noise", data) is None
    # An item inside something that is not a shared type: pycrdt refuses it with an error of
    # another kind.
    inside = bytes([1, 2, 1, 0, 4, 1, 7]) + b"content" + bytes([1]) + b"a"
    inside += bytes([4, 0, 1, 0, 1]) + b"b" + bytes([0])
    with pytest.raises(RuntimeError):
        Doc().apply_update(inside)
    assert decode_state(inside, {}) is None


def test_a_state_of_too_many_items_is_not_taken(monkeypatch: pytest.MonkeyPatch) -> None:
    """#1237: what is deleted does not show in the JSON, but takes memory once read."""
    doc: Doc[Any] = Doc()
    pages = doc.get("pages", type=Map)
    for _ in range(50):
        pages["a"] = 1.0
    data = encode_doc(doc)
    assert decode_state(doc.get_update(), data) is not None
    monkeypatch.setattr("trameo.transfer.workspace_archive.MAX_ITEMS", 1)
    assert decode_state(doc.get_update(), data) is None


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
