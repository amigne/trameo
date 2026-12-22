"""Covers shipped with Trameo (#29), and the images of a workspace reused as covers."""

import uuid
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc

from tests.conftest import Account, MakeAccount
from tests.test_files import PNG, _upload
from trameo.api.v1.pages import front_matter
from trameo.core.planned import Cover
from trameo.documents.cover_gallery import GALLERY, gallery_path
from trameo.documents.covers import cover_file_ids, page_cover, read_cover
from trameo.documents.tree import NewItem, add_items


def test_the_gallery_is_shipped() -> None:
    kinds = {c.kind for c in GALLERY}
    assert kinds == {"color", "gradient", "photo"}
    for cover in GALLERY:
        path = gallery_path(cover.name)
        assert path is not None, cover.name
        assert path.read_bytes()[:3] == b"\xff\xd8\xff", cover.name
        assert (cover.kind == "photo") == (cover.credit is not None and cover.source is not None)
    assert gallery_path("../secret") is None
    assert gallery_path("nope") is None


def test_a_gallery_cover_is_stored_by_name_and_exported() -> None:
    assert read_cover({"gallery": "photo-dunes", "position": 30}) == Cover(
        None, None, None, 30.0, "photo-dunes"
    )
    # A name this version does not ship is kept as it is.
    assert read_cover({"gallery": "photo-later"}) == Cover(None, None, None, 50.0, "photo-later")
    assert read_cover({"gallery": "../x"}) is None
    assert Cover(None, None, None, 30.0, "photo-dunes").as_json() == {
        "gallery": "photo-dunes",
        "position": 30.0,
    }
    doc: Doc[Any] = Doc()
    page = uuid4()
    add_items(
        doc,
        [NewItem(page, "page", "Dunes", cover=Cover(None, None, None, 50.0, "photo-dunes"))],
        None,
    )
    assert page_cover(doc, page) == Cover(None, None, None, 50.0, "photo-dunes")
    assert cover_file_ids(doc) == set()
    assert front_matter(doc, page) == "---\ncover: couvertures/photo-dunes.jpg\n---\n\n"


@pytest.mark.db
async def test_the_gallery_api(client: httpx.AsyncClient, alice: Account) -> None:
    listed = await client.get("/api/v1/covers/gallery", headers=alice.headers)
    assert listed.status_code == 200
    names = [c["name"] for c in listed.json()]
    assert "photo-great-wave" in names
    assert "gradient-ocean" in names
    image = await client.get("/api/v1/covers/gallery/gradient-ocean.jpg")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/jpeg"
    assert (await client.get("/api/v1/covers/gallery/nope.jpg")).status_code == 404


@pytest.mark.db
async def test_the_images_of_a_workspace(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    files = app.state.services.files
    workspace = uuid.UUID(alice.workspace_id)
    used, unused, text = (str(uuid4()) for _ in range(3))
    assert (await _upload(client, alice, file_id=used, name="harbour.png")).status_code in (
        200,
        201,
    )
    assert (await _upload(client, alice, file_id=unused, name="draft.png")).status_code in (
        200,
        201,
    )
    assert (
        await _upload(client, alice, PNG, "text/plain", "notes.txt", file_id=text)
    ).status_code in (200, 201)
    page = uuid4()
    await files.replace_refs(page, workspace, {uuid.UUID(used), uuid.UUID(text)})

    url = f"/api/v1/workspaces/{alice.workspace_id}/images"
    found = await client.get(url, headers=alice.headers)
    assert found.status_code == 200, found.text
    # Only the images the pages use.
    assert [i["id"] for i in found.json()] == [used]
    assert (await client.get(url, headers=alice.headers, params={"q": "harb"})).json()[0][
        "name"
    ] == "harbour.png"
    assert (await client.get(url, headers=alice.headers, params={"q": "zzz"})).json() == []
    assert (await client.get(url, headers=alice.headers, params={"q": "%"})).json() == []
    # Not a member: the workspace is not revealed.
    assert (await client.get(url, headers=bob.headers)).status_code == 404
