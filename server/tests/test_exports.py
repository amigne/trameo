"""Markdown export of a whole workspace (#12, ADR 0029)."""

import io
import zipfile
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import yaml
from pycrdt import Doc, Map, XmlFragment
from sqlalchemy import text

from tests.conftest import Account
from tests.test_import import PNG, _wait, zip_bytes
from trameo.blocks import fragment_to_json
from trameo.documents import NewItem, add_items, read_tags, read_tree
from trameo.documents.markdown_export import (
    export_layout,
    file_name,
    relative_href,
    rewrite_links,
)
from trameo.jobs.exports import WorkspaceExporter, remove_archives, run_export
from trameo.transfer.exports import ExportJobs
from trameo.workspaces import root_doc_id


def test_file_names_are_valid_everywhere() -> None:
    assert file_name("Plan: été/hiver?") == "Plan- été-hiver-"
    assert file_name("  Notes.  ") == "Notes"
    assert file_name("") == "Untitled"
    assert file_name(".cache") == "Untitled.cache"
    assert file_name("CON") == "CON-"
    assert len(file_name("x" * 300)) == 120


def test_relative_links() -> None:
    assert relative_href("A.md", "B.md") == "B.md"
    assert relative_href("A/B.md", "C/D e.md", "une-idée") == "../C/D%20e.md#une-idée"
    assert relative_href("A/B/C.md", "A.md") == "../../A.md"
    assert relative_href("A.md", "Dossier (2)/") == "Dossier%20%282%29/"


def test_layout_of_a_workspace() -> None:
    doc: Doc[Any] = Doc()
    folder, page, child, twin, gone, under_gone, fichiers, base, row = (uuid4() for _ in range(9))
    add_items(
        doc,
        [
            NewItem(folder, "folder", "Projets"),
            NewItem(page, "page", "Plan", parent_id=folder),
            NewItem(child, "page", "Étape", parent_id=page),
            NewItem(twin, "page", "plan", parent_id=folder),
            NewItem(gone, "page", "Corbeille"),
            NewItem(under_gone, "page", "Dessous", parent_id=gone),
            NewItem(fichiers, "page", "Fichiers"),
            NewItem(base, "database", "Lectures"),
            NewItem(row, "page", "Livre", parent_id=base),
            NewItem(uuid4(), "whiteboard", "Inconnu"),
            NewItem(uuid4(), "folder", "Vide"),
        ],
        None,
    )
    doc.get("pages", type=Map)[str(gone)]["trashedAt"] = 1.0
    layout = export_layout(doc)
    paths = {i.node.title: (i.path, i.directory) for i in layout.items}
    assert paths == {
        "Projets": (None, "Projets"),
        "Plan": ("Projets/Plan.md", "Projets/Plan"),
        "Étape": ("Projets/Plan/Étape.md", ""),
        # Same name but for the case: a second file, not an overwrite on macOS/Windows.
        "plan": ("Projets/plan (2).md", ""),
        # `fichiers` holds the attached files of each directory.
        "Fichiers": ("Fichiers (2).md", ""),
        "Lectures": ("Lectures.md", "Lectures"),
        "Livre": ("Lectures/Livre.md", ""),
        "Vide": (None, "Vide"),
    }
    assert layout.href("Projets/Plan/Étape.md", str(twin)) == "../plan%20%282%29.md"
    assert layout.href("Lectures.md", str(folder)) == "Projets/"
    assert layout.href("Lectures.md", str(gone)) is None


def test_links_to_application_pages_are_rewritten() -> None:
    target = uuid4()
    doc = {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {
                        "type": "text",
                        "text": "voir",
                        "marks": [{"type": "link", "attrs": {"href": f"/p/{target}#titre"}}],
                    },
                    {
                        "type": "text",
                        "text": "ailleurs",
                        "marks": [{"type": "link", "attrs": {"href": "https://e.org"}}],
                    },
                ],
            }
        ],
    }
    out = rewrite_links(doc, lambda pid, anchor: f"{pid}.md#{anchor}")
    marks = [n["marks"][0]["attrs"]["href"] for n in out["content"][0]["content"]]
    assert marks == [f"{target}.md#titre", "https://e.org"]
    assert doc["content"][0]["content"][0]["marks"][0]["attrs"]["href"] == f"/p/{target}#titre"


def test_old_archives_are_removed(tmp_path: Path) -> None:
    kept, dropped = uuid4(), uuid4()
    for name in (f"{kept}.zip", f"{dropped}.zip", ".export-abc.zip"):
        (tmp_path / name).write_bytes(b"x")
    assert remove_archives(tmp_path, {kept}) == 1
    # A temporary file is being written by a running export.
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([f"{kept}.zip", ".export-abc.zip"])


async def _export(client: httpx.AsyncClient, account: Account, workspace_id: str) -> bytes:
    """Asks for an export, runs the worker job here, downloads the archive."""
    app = client._transport.app  # type: ignore[attr-defined]
    services = app.state.services
    response = await client.post(
        f"/api/v1/workspaces/{workspace_id}/exports", headers=account.headers
    )
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "pending"
    # Asked again while waiting: the same export.
    again = await client.post(f"/api/v1/workspaces/{workspace_id}/exports", headers=account.headers)
    assert again.json()["id"] == job["id"]
    not_ready = await client.get(f"/api/v1/exports/{job['id']}/archive", headers=account.headers)
    assert not_ready.status_code == 409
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
    status = await client.get(f"/api/v1/exports/{job['id']}", headers=account.headers)
    assert status.json()["status"] == "done", status.text
    assert status.json()["expires_at"] is not None
    archive = await client.get(f"/api/v1/exports/{job['id']}/archive", headers=account.headers)
    assert archive.status_code == 200
    assert archive.headers["content-type"] == "application/zip"
    return archive.content


@pytest.mark.db
async def test_export_then_import_again(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    created = await client.post(
        "/api/v1/workspaces", headers=alice.headers, json={"name": "Équipe"}
    )
    workspace = created.json()["id"]
    vault = zip_bytes(
        {
            "Coffre/Accueil.md": "---\ntags: [projet]\nicon: 🏠\ncreated: 2026-01-02\n---\n"
            "Voir [[Idées#Une idée]] et ![[photo.png]]",
            "Coffre/Notes/Idées.md": "## Une idée\n\nRetour vers [[Accueil]].",
            "Coffre/Projet.md": "Le projet.",
            "Coffre/Projet/Tâche.md": "Une tâche de [[Projet]].",
            "Coffre/photo.png": PNG,
        }
    )
    imported = await client.post(
        f"/api/v1/workspaces/{workspace}/imports?source=obsidian",
        headers=alice.headers,
        content=vault,
    )
    assert (await _wait(client, alice, imported.json()["id"]))["status"] == "done"

    data = await _export(client, alice, workspace)
    archive = zipfile.ZipFile(io.BytesIO(data))
    names = archive.namelist()
    top = "Équipe/"
    assert all(n.startswith(top) for n in names), names
    (folder,) = {n[len(top) :].split("/")[0] for n in names}
    assert folder.startswith("Obsidian import")
    base = f"{top}{folder}/"
    files = sorted(n[len(base) :] for n in names)
    image = next(f for f in files if f.startswith("fichiers/"))
    assert files == ["Accueil.md", "Notes/Idées.md", "Projet.md", "Projet/Tâche.md", image]
    accueil = archive.read(base + "Accueil.md").decode()
    front = yaml.safe_load(accueil.split("---\n")[1])
    assert front["title"] == "Accueil"
    assert front["icon"] == "🏠"
    assert front["tags"] == ["projet"]
    assert front["created"].startswith("2026-01-02")
    assert "[Idées](Notes/Idées.md#une-idée)" in accueil
    assert f"]({image})" in accueil
    assert archive.read(base + image) == PNG
    idees = archive.read(base + "Notes/Idées.md").decode()
    assert "[Accueil](../Accueil.md)" in idees
    assert "[Projet](../Projet.md)" in archive.read(base + "Projet/Tâche.md").decode()

    # Read back by the import: the same tree, links and files.
    other = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Copie"})
    other_id = other.json()["id"]
    again = await client.post(
        f"/api/v1/workspaces/{other_id}/imports?source=markdown",
        headers=alice.headers,
        content=data,
    )
    job = await _wait(client, alice, again.json()["id"])
    assert job["status"] == "done", job
    assert job["report"]["warnings"] == []
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    root = (await services.store.load(root_doc_id(UUID(other_id)))).doc
    tree = {n.title: n for n in read_tree(root)}
    assert tree["Tâche"].parent_id == tree["Projet"].id
    assert tree["Idées"].parent_id == tree["Notes"].id
    assert tree["Notes"].parent_id == tree[folder].id
    assert tree["Accueil"].icon == "🏠"
    assert [t.name for t in read_tags(root).tags] == ["projet"]
    page = (await services.store.load(str(tree["Accueil"].id))).doc
    content = fragment_to_json(page.get("content", type=XmlFragment))
    flat = str(content)
    assert str(tree["Idées"].id) in flat
    assert any(n["type"] == "image" for n in content["content"])

    # Only owners export, and an export belongs to the owner who asked for it.
    exports = await client.get(f"/api/v1/workspaces/{workspace}/exports", headers=alice.headers)
    mine = exports.json()[0]["id"]
    for role in ("editor", "viewer"):
        member = await make_account(workspace, role)
        refused = await client.post(
            f"/api/v1/workspaces/{workspace}/exports", headers=member.headers
        )
        assert refused.status_code == 403, role
        listed = await client.get(f"/api/v1/workspaces/{workspace}/exports", headers=member.headers)
        assert listed.status_code == 403
        assert (
            await client.get(f"/api/v1/exports/{mine}", headers=member.headers)
        ).status_code == 404
        hidden = await client.get(f"/api/v1/exports/{mine}/archive", headers=member.headers)
        assert hidden.status_code == 404
    co_owner = await make_account(workspace, "owner")
    assert (
        await client.get(f"/api/v1/exports/{mine}", headers=co_owner.headers)
    ).status_code == 404
    listed = await client.get(f"/api/v1/workspaces/{workspace}/exports", headers=co_owner.headers)
    assert listed.json() == []
    stranger = await make_account()
    refused = await client.post(f"/api/v1/workspaces/{workspace}/exports", headers=stranger.headers)
    assert refused.status_code == 404


async def test_old_and_stalled_exports_expire(client: httpx.AsyncClient, alice: Account) -> None:
    """#562: a downloadable archive expires after a day, an export stalled for six hours
    fails, and a row is forgotten after a month; only the others keep their archive."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    jobs = ExportJobs(services.engine)
    workspace, user = UUID(alice.workspace_id), UUID(alice.user_id)
    fresh, old, stalled, waiting, ancient = [
        (await jobs.create(workspace, user)).id for _ in range(5)
    ]
    await jobs.update(fresh, status="done")
    await jobs.update(old, status="done")
    await jobs.update(ancient, status="done")
    async with services.engine.begin() as conn:
        await conn.execute(
            text("UPDATE export_jobs SET finished_at = now() - interval '25 hours' WHERE id = :i"),
            {"i": old},
        )
        await conn.execute(
            text("UPDATE export_jobs SET created_at = now() - interval '7 hours' WHERE id = :i"),
            {"i": stalled},
        )
        await conn.execute(
            text("UPDATE export_jobs SET created_at = now() - interval '31 days' WHERE id = :i"),
            {"i": ancient},
        )
    gone = set(await jobs.expire())
    assert {old, stalled} <= gone
    assert not {fresh, waiting} & gone
    assert (await jobs.get(old)).status == "expired"  # type: ignore[union-attr]
    failed = await jobs.get(stalled)
    assert failed is not None
    assert (failed.status, failed.error_code) == ("failed", "export_interrupted")
    assert await jobs.get(ancient) is None
    live = await jobs.live_ids()
    assert {fresh, waiting} <= live
    assert not {old, stalled, ancient} & live
