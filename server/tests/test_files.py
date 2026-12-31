"""Attached files: upload, download, references from pages, cleanup, export (ADR 0008)."""

import io
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, XmlFragment
from sqlalchemy import select

from tests.conftest import Account, MakeAccount, attach_page
from trameo.api.bootstrap import Services, page_file_ids
from trameo.api.v1.files import content_disposition
from trameo.blocks import collect_file_ids, export_path, write_fragment
from trameo.files import clean_media_type, clean_name, is_inline
from trameo.files.models import AttachmentRef

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


# --- Without a database ---------------------------------------------------------


async def page_refs(services: Services, page_id: uuid.UUID) -> set[uuid.UUID]:
    """The files the page cites, as projected."""
    async with services.engine.connect() as conn:
        rows = await conn.execute(
            select(AttachmentRef.attachment_id).where(AttachmentRef.page_id == page_id)
        )
        return {row[0] for row in rows}


def test_export_path_same_as_the_client() -> None:
    file_id = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
    assert export_path(file_id, "Photo de vacances (1).jpg") == (
        "fichiers/0f1e2d3c-Photo-de-vacances--1-.jpg"
    )
    assert export_path(file_id, "") == "fichiers/0f1e2d3c-fichier"
    assert export_path(file_id, "a/b\\c:d*e?f#g%h[i]") == "fichiers/0f1e2d3c-a-b-c-d-e-f-g-h-i-"
    assert export_path(file_id, "Été.pdf") == "fichiers/0f1e2d3c-Été.pdf"


def test_recording_of_cited_files() -> None:
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    doc = {
        "type": "doc",
        "content": [
            {"type": "image", "attrs": {"fileId": a}, "content": [{"type": "text", "text": "x"}]},
            {
                "type": "callout",
                "content": [{"type": "file", "attrs": {"fileId": b, "name": "n"}}],
            },
            {"type": "file", "attrs": {"fileId": "pas-un-uuid"}},
            {"type": "file", "attrs": {"fileId": a.upper()}},
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": "t", "marks": [{"type": "x", "attrs": {"fileId": b}}]}
                ],
            },
        ],
    }
    assert collect_file_ids(doc) == {uuid.UUID(a), uuid.UUID(b)}


def test_names_and_types_cleaned() -> None:
    assert clean_name("  ../secret\x00.txt ") == "..-secret.txt"
    assert clean_name("") == "file"
    assert clean_name("é" * 300) == "é" * 255
    assert clean_media_type("Image/PNG; charset=x") == "image/png"
    assert clean_media_type("text/html<script>") == "application/octet-stream"
    assert clean_media_type(None) == "application/octet-stream"
    for media in ("image/png", "video/webm", "audio/ogg", "application/pdf"):
        assert is_inline(media)
    for media in ("text/html", "application/xhtml+xml", "text/plain"):
        assert not is_inline(media)


def test_file_name_in_the_header() -> None:
    assert content_disposition("inline", 'Été "1".png') == (
        "inline; filename=\"_t_ _1_.png\"; filename*=UTF-8''%C3%89t%C3%A9%20%221%22.png"
    )


# --- With a database ------------------------------------------------------------


def _url(account: Account, file_id: str, name: str = "image.png") -> str:
    return f"/api/v1/workspaces/{account.workspace_id}/files/{file_id}?name={name}"


async def _upload(
    client: httpx.AsyncClient,
    account: Account,
    content: bytes = PNG,
    media: str = "image/png",
    name: str = "image.png",
    file_id: str | None = None,
) -> httpx.Response:
    file_id = file_id or str(uuid.uuid4())
    return await client.put(
        _url(account, file_id, name),
        headers={**account.headers, "Content-Type": media},
        content=content,
    )


def _services(app: FastAPI) -> Services:
    services: Services = app.state.services
    return services


@pytest.mark.db
async def test_replayable_upload_and_conflicts(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    file_id = str(uuid.uuid4())
    first = await _upload(client, alice, file_id=file_id)
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["name"] == "image.png"
    assert body["media_type"] == "image/png"
    assert body["size"] == len(PNG)
    # Replayed after a cut: same answer, without duplicates.
    again = await _upload(client, alice, file_id=file_id)
    assert again.status_code == 200
    assert again.json()["id"] == file_id
    # Another content under the same id: refused.
    other = await _upload(client, alice, content=b"autre", file_id=file_id)
    assert other.status_code == 409
    # Same id in another workspace: refused.
    bob = await make_account()
    assert (await _upload(client, bob, file_id=file_id)).status_code == 409
    # Someone else's workspace: its existence is not revealed.
    response = await client.put(_url(alice, str(uuid.uuid4())), headers=bob.headers, content=PNG)
    assert response.status_code == 404


@pytest.mark.db
async def test_reader_cannot_upload(
    client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "P"})
    viewer = await make_account(shared.json()["id"], "viewer")
    response = await client.put(
        f"/api/v1/workspaces/{shared.json()['id']}/files/{uuid.uuid4()}?name=x",
        headers=viewer.headers,
        content=PNG,
    )
    assert response.status_code == 403


@pytest.mark.db
async def test_maximum_size(app: FastAPI, client: httpx.AsyncClient, alice: Account) -> None:
    files = _services(app).files
    files.max_size, previous = 10, files.max_size
    try:
        # Announced in advance, then found out while reading (chunked upload).
        assert (await _upload(client, alice, content=b"x" * 11)).status_code == 413

        async def chunks() -> Any:
            for _ in range(3):
                yield b"xxxxx"

        response = await client.put(
            _url(alice, str(uuid.uuid4())), headers=alice.headers, content=chunks()
        )
        assert response.status_code == 413
        assert (await _upload(client, alice, content=b"x" * 10)).status_code == 201
    finally:
        files.max_size = previous
    staging = list((files.storage.root / "tmp").iterdir())  # type: ignore[attr-defined]
    assert staging == []


@pytest.mark.db
async def test_download_and_security_headers(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    image = (await _upload(client, alice)).json()["id"]
    response = await client.get(f"/api/v1/files/{image}", headers=alice.headers)
    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]
    assert response.headers["content-disposition"].startswith("inline;")
    # Forced download.
    forced = await client.get(f"/api/v1/files/{image}?download=true", headers=alice.headers)
    assert forced.headers["content-disposition"].startswith("attachment;")
    # Cache: the content of an id never changes.
    etag = response.headers["etag"]
    cached = await client.get(
        f"/api/v1/files/{image}", headers={**alice.headers, "If-None-Match": etag}
    )
    assert cached.status_code == 304
    # Partial read (videos).
    part = await client.get(
        f"/api/v1/files/{image}", headers={**alice.headers, "Range": "bytes=0-3"}
    )
    assert part.status_code == 206
    assert part.content == PNG[:4]

    # An HTML page is never displayed: download, and sandboxed if opened.
    html = (
        await _upload(client, alice, b"<script>alert(1)</script>", "text/html", "x.html")
    ).json()["id"]
    response = await client.get(f"/api/v1/files/{html}", headers=alice.headers)
    assert response.headers["content-disposition"].startswith("attachment;")
    assert "sandbox" in response.headers["content-security-policy"]

    # The PDF is displayed in Trameo only, without a sandbox (the browser's viewer).
    pdf = (await _upload(client, alice, b"%PDF-1.7", "application/pdf", "d.pdf")).json()["id"]
    response = await client.get(f"/api/v1/files/{pdf}", headers=alice.headers)
    assert response.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert response.headers["x-frame-options"] == "SAMEORIGIN"

    # Another account does not see it.
    bob = await make_account()
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 404
    assert (
        await client.get(f"/api/v1/files/{uuid.uuid4()}", headers=alice.headers)
    ).status_code == 404


def _page_doc(*blocks: dict[str, Any]) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    write_fragment(doc.get("content", type=XmlFragment), {"type": "doc", "content": list(blocks)})
    return doc


@pytest.mark.db
async def test_file_copied_into_another_workspace_stays_readable(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    services = _services(app)
    image = (await _upload(client, alice)).json()["id"]
    bob = await make_account()
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 404
    # Alice pastes the block into one of Bob's pages (a shared workspace, for example).
    page = await attach_page(migrated, bob.workspace_id)
    doc = _page_doc({"type": "image", "attrs": {"fileId": image, "name": "image.png"}})
    assert page_file_ids(doc) == {uuid.UUID(image)}
    await _project_refs(services, page, doc, uuid.UUID(alice.user_id))
    assert await page_refs(services, uuid.UUID(page)) == {uuid.UUID(image)}
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 200


async def _project_refs(services: Services, page: str, doc: Doc[Any], writer: uuid.UUID) -> None:
    services.references.delay = 0
    try:
        services.references.notify(uuid.UUID(page), doc, writer)
        await services.references.flush()
    finally:
        services.references.delay = 2.0


@pytest.mark.db
async def test_citing_a_foreign_file_id_does_not_grant_access(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    """Knowing the id of a file is not enough: Bob cites Alice's file in his own page."""
    services = _services(app)
    image = (await _upload(client, alice)).json()["id"]
    bob = await make_account()
    page = await attach_page(migrated, bob.workspace_id)
    doc = _page_doc({"type": "image", "attrs": {"fileId": image, "name": "image.png"}})
    await services.store.append(page, doc.get_update())
    await _project_refs(services, page, doc, uuid.UUID(bob.user_id))
    assert await page_refs(services, uuid.UUID(page)) == {uuid.UUID(image)}
    assert await services.files.granted_refs(uuid.UUID(page)) == set()
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 404
    # A later change by Bob alone grants nothing more.
    await _project_refs(services, page, doc, uuid.UUID(bob.user_id))
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 404

    # The zip export of his page leaves the file out.
    response = await client.get(f"/api/v1/pages/{page}/archive", headers=bob.headers)
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.namelist() == ["test.md"]

    # Alice, who can read it, changes the page too: the citation is not hers.
    await _project_refs(services, page, doc, uuid.UUID(alice.user_id))
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 404

    # The file removed, then cited by Alice: this one is granted.
    await _project_refs(services, page, _page_doc({"type": "paragraph"}), uuid.UUID(bob.user_id))
    await _project_refs(services, page, doc, uuid.UUID(alice.user_id))
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 200


@pytest.mark.db
async def test_a_shared_file_is_moved_inside_its_workspace(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    """Shared by Alice in the workspace of Bob, a file stays readable where he moves it, even
    after it left every page (#1070)."""
    services = _services(app)
    image, other = [
        (await _upload(client, alice, content=PNG + n)).json()["id"] for n in (b"a", b"b")
    ]
    bob, carol = await make_account(), await make_account()
    source = await attach_page(migrated, bob.workspace_id)
    target = await attach_page(migrated, bob.workspace_id)
    elsewhere = await attach_page(migrated, carol.workspace_id)
    empty = _page_doc({"type": "paragraph"})
    doc = _page_doc({"type": "image", "attrs": {"fileId": image, "name": "image.png"}})
    both = _page_doc(
        {"type": "image", "attrs": {"fileId": image, "name": "image.png"}},
        {"type": "image", "attrs": {"fileId": other, "name": "other.png"}},
    )
    await _project_refs(services, source, doc, uuid.UUID(alice.user_id))
    await _project_refs(services, source, empty, uuid.UUID(bob.user_id))
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 404

    # The other file was never shared here: knowing its id is still not enough.
    await _project_refs(services, target, both, uuid.UUID(bob.user_id))
    assert await services.files.granted_refs(uuid.UUID(target)) == {uuid.UUID(image)}
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 200
    assert (await client.get(f"/api/v1/files/{other}", headers=bob.headers)).status_code == 404

    # Nor does the sharing hold in another workspace.
    await _project_refs(services, elsewhere, doc, uuid.UUID(carol.user_id))
    assert await services.files.granted_refs(uuid.UUID(elsewhere)) == set()


@pytest.mark.db
@pytest.mark.parametrize("citing", ["alice", "bob", "nobody"])
async def test_a_citation_belongs_to_the_account_that_wrote_it(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
    citing: str,
) -> None:
    """Two people write at the same time: the one who cites the file decides."""
    services = _services(app)
    image = (await _upload(client, alice)).json()["id"]
    bob = await make_account()
    page = uuid.UUID(await attach_page(migrated, bob.workspace_id))
    doc = _page_doc({"type": "image", "attrs": {"fileId": image, "name": "image.png"}})
    citation = doc.get_update()
    other = _page_doc({"type": "paragraph"}).get_update()
    services.references.delay = 0.05
    try:
        for name, account in (("alice", alice), ("bob", bob)):
            update = citation if name == citing else other
            services.references.notify(page, doc, uuid.UUID(account.user_id), update)
        await services.references.flush()
    finally:
        services.references.delay = 2.0
    granted = await services.files.granted_refs(page)
    assert granted == ({uuid.UUID(image)} if citing == "alice" else set())


@pytest.mark.db
async def test_the_synced_changes_say_who_cites_a_file(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    services = _services(app)
    first, second = [
        (await _upload(client, alice, content=PNG + n)).json()["id"] for n in (b"a", b"b")
    ]
    bob = await make_account()
    page = await attach_page(migrated, bob.workspace_id)
    services.references.delay = 0.05
    try:
        for account, image in ((alice, first), (bob, second)):
            doc = _page_doc({"type": "image", "attrs": {"fileId": image, "name": "image.png"}})
            await services.hub.apply_server_update(
                page, doc.get_update(), uuid.UUID(account.user_id)
            )
        await services.references.flush()
    finally:
        services.references.delay = 2.0
    assert await page_refs(services, uuid.UUID(page)) == {uuid.UUID(first), uuid.UUID(second)}
    assert await services.files.granted_refs(uuid.UUID(page)) == {uuid.UUID(first)}


@pytest.mark.db
@pytest.mark.parametrize("citing", ["alice", "bob"])
async def test_a_file_cited_before_its_upload_is_decided_after_it(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
    citing: str,
) -> None:
    services = _services(app)
    bob = await make_account()
    page = uuid.UUID(await attach_page(migrated, bob.workspace_id))
    image = uuid.uuid4()
    doc = _page_doc({"type": "image", "attrs": {"fileId": str(image), "name": "image.png"}})
    author, other = (alice, bob) if citing == "alice" else (bob, alice)
    typing = _page_doc({"type": "paragraph"}).get_update()
    services.references.delay = 0
    try:
        services.references.notify(page, doc, uuid.UUID(author.user_id), doc.get_update())
        await services.references.flush()
        assert (await _upload(client, alice, file_id=str(image))).status_code in (200, 201)
        services.references.notify(page, doc, uuid.UUID(other.user_id), typing)
        await services.references.flush()
    finally:
        services.references.delay = 2.0
    granted = await services.files.granted_refs(page)
    assert granted == ({image} if citing == "alice" else set())


@pytest.mark.db
@pytest.mark.parametrize("uploaded", ["before", "after"])
@pytest.mark.parametrize("citing", ["alice", "bob"])
async def test_who_cited_a_file_is_kept_after_an_error(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
    monkeypatch: pytest.MonkeyPatch,
    citing: str,
    uploaded: str,
) -> None:
    """The database fails while the citation is recorded (#1069)."""
    services = _services(app)
    bob = await make_account()
    page = uuid.UUID(await attach_page(migrated, bob.workspace_id))
    image = uuid.uuid4()
    doc = _page_doc({"type": "image", "attrs": {"fileId": str(image), "name": "image.png"}})
    author, other = (alice, bob) if citing == "alice" else (bob, alice)
    typing = _page_doc({"type": "paragraph"}).get_update()

    async def failing(*_args: Any) -> None:
        raise OSError("the database is away")

    services.references.delay = 0
    try:
        if uploaded == "before":
            assert (await _upload(client, alice, file_id=str(image))).status_code == 201
            update = doc.get_update()
        else:
            services.references.notify(page, doc, uuid.UUID(author.user_id), doc.get_update())
            await services.references.flush()
            assert (await _upload(client, alice, file_id=str(image))).status_code == 201
            update = typing
        with monkeypatch.context() as patch:
            patch.setattr(services.files, "replace_refs", failing)
            services.references.notify(page, doc, uuid.UUID(author.user_id), update)
            await services.references.flush()
        assert await services.files.granted_refs(page) == set()
        services.references.notify(page, doc, uuid.UUID(other.user_id), typing)
        await services.references.flush()
    finally:
        services.references.delay = 2.0
    granted = await services.files.granted_refs(page)
    assert granted == ({image} if citing == "alice" else set())


@pytest.mark.db
async def test_a_batch_with_one_unauthorized_writer_grants_nothing(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    services = _services(app)
    image = (await _upload(client, alice)).json()["id"]
    bob = await make_account()
    page = uuid.UUID(await attach_page(migrated, bob.workspace_id))
    doc = _page_doc({"type": "image", "attrs": {"fileId": image, "name": "image.png"}})
    services.references.delay = 0.05
    try:
        services.references.notify(page, doc, uuid.UUID(alice.user_id))
        services.references.notify(page, doc, uuid.UUID(bob.user_id))
        await services.references.flush()
    finally:
        services.references.delay = 2.0
    assert await services.files.granted_refs(page) == set()


@pytest.mark.db
@pytest.mark.parametrize("listed", [True, False], ids=["listed", "not listed"])
async def test_a_list_of_files_speaks_for_these_files_only(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    make_account: MakeAccount,
    listed: bool,
) -> None:
    services = _services(app)
    first, second = [
        uuid.UUID((await _upload(client, alice, content=PNG + n)).json()["id"])
        for n in (b"a", b"b")
    ]
    bob = await make_account()
    page = uuid.UUID(await attach_page(migrated, bob.workspace_id))
    doc = _page_doc(
        {"type": "image", "attrs": {"fileId": str(first), "name": "a.png"}},
        {"type": "image", "attrs": {"fileId": str(second), "name": "b.png"}},
    )
    # The id is not written in one piece in what Bob sends.
    update = doc.get_update().replace(str(second).encode(), str(second).upper().encode())
    services.references.delay = 0.05
    try:
        cited = frozenset({first, second} if listed else {first})
        services.references.notify(page, cited, uuid.UUID(alice.user_id))
        services.references.notify(page, doc, uuid.UUID(bob.user_id), update)
        await services.references.flush()
    finally:
        services.references.delay = 2.0
    assert await page_refs(services, page) == {first, second}
    granted = await services.files.granted_refs(page)
    assert (second in granted) == listed


@pytest.mark.db
@pytest.mark.parametrize("recorded", [True, False], ids=["recorded", "waiting"])
@pytest.mark.parametrize("settled", [True, False], ids=["in the tree", "not in the tree yet"])
async def test_a_list_read_earlier_does_not_replace_the_document(
    app: FastAPI,
    client: httpx.AsyncClient,
    migrated: str,
    alice: Account,
    recorded: bool,
    settled: bool,
) -> None:
    """An import gives the files of a page again once it is in the tree: the page may have
    been changed since they were read (#896)."""
    services = _services(app)
    first, second = [
        uuid.UUID(
            (await _upload(client, alice, name=f"{n.decode()}.png", content=PNG + n)).json()["id"]
        )
        for n in (b"a", b"b")
    ]
    writer = uuid.UUID(alice.user_id)
    page = uuid.uuid4()
    if settled:
        page = uuid.UUID(await attach_page(migrated, alice.workspace_id))
    doc = _page_doc({"type": "image", "attrs": {"fileId": str(second), "name": "b.png"}})
    services.references.delay = 0
    try:
        services.references.notify(page, doc, writer)
        if recorded:
            await services.references.flush()
        services.references.notify(page, frozenset({first}), writer)
        await services.references.flush()
        assert await page_refs(services, page) == {second}
        # Also once every file was removed from the page.
        services.references.notify(page, _page_doc({"type": "paragraph"}), writer)
        if recorded:
            await services.references.flush()
        services.references.notify(page, frozenset({first}), writer)
        await services.references.flush()
        assert await page_refs(services, page) == set()
    finally:
        services.references.delay = 2.0


@pytest.mark.db
async def test_image_listed_after_a_cleanup_before_its_use(
    app: FastAPI, client: httpx.AsyncClient, migrated: str, alice: Account
) -> None:
    """The cleanup may run between the upload of an image and its use by a page (#848)."""
    files, workspace = _services(app).files, uuid.UUID(alice.workspace_id)
    image = uuid.UUID((await _upload(client, alice, name="late.png", content=PNG)).json()["id"])
    page = uuid.UUID(await attach_page(migrated, alice.workspace_id))
    live = await _services(app).documents.all_page_ids()
    await files.collect_garbage(live, grace=timedelta(days=30))
    await files.replace_refs(page, workspace, {image})
    assert [i.id for i in await files.images(workspace, "late.png")] == [image]


@pytest.mark.db
async def test_cleanup_after_the_delay(
    app: FastAPI, client: httpx.AsyncClient, migrated: str, alice: Account
) -> None:
    services = _services(app)
    files = services.files
    kept = (await _upload(client, alice, content=b"garde")).json()["id"]
    dropped = (await _upload(client, alice, content=b"jete")).json()["id"]
    shared = (await _upload(client, alice, content=b"garde")).json()["id"]  # same content
    page = uuid.UUID(await attach_page(migrated, alice.workspace_id))
    await files.replace_refs(page, uuid.UUID(alice.workspace_id), {uuid.UUID(kept)})
    live = await services.documents.all_page_ids()
    assert page in live
    now = datetime.now(UTC)

    await files.collect_garbage(live, grace=timedelta(days=30), blob_grace=timedelta(0), now=now)
    assert await files.get(uuid.UUID(dropped)) is not None  # marked, not deleted yet

    # The page comes back to it (undo): the mark goes away.
    await files.replace_refs(
        page, uuid.UUID(alice.workspace_id), {uuid.UUID(kept), uuid.UUID(dropped)}
    )
    await files.collect_garbage(live, grace=timedelta(days=30), blob_grace=timedelta(0), now=now)
    await files.replace_refs(page, uuid.UUID(alice.workspace_id), {uuid.UUID(kept)})
    later = now + timedelta(days=10)
    await files.collect_garbage(live, grace=timedelta(days=30), blob_grace=timedelta(0), now=later)
    assert await files.get(uuid.UUID(dropped)) is not None

    # Cited by a past version of the page (#87): kept as long as the page exists.
    await files.collect_garbage(
        live, grace=timedelta(days=30), blob_grace=timedelta(0), now=later + timedelta(days=31)
    )
    assert await files.get(uuid.UUID(dropped)) is not None

    # The page is erased for good: 30 days after the mark, deleted, content included.
    await files.drop_page_refs([page])
    await files.replace_refs(page, uuid.UUID(alice.workspace_id), {uuid.UUID(kept)})
    dropped_sha = (await files.get(uuid.UUID(dropped))).sha256  # type: ignore[union-attr]
    await files.collect_garbage(live, grace=timedelta(days=30), blob_grace=timedelta(0), now=later)
    report = await files.collect_garbage(
        live, grace=timedelta(days=30), blob_grace=timedelta(0), now=later + timedelta(days=31)
    )
    assert report.attachments >= 1
    assert await files.get(uuid.UUID(dropped)) is None
    assert not files.storage.exists(dropped_sha)
    assert await files.get(uuid.UUID(kept)) is not None
    # `shared` was in no page: deleted, but its content still serves `kept`.
    assert await files.get(uuid.UUID(shared)) is None
    kept_sha = (await files.get(uuid.UUID(kept))).sha256  # type: ignore[union-attr]
    assert files.storage.exists(kept_sha)

    # A page deleted for good no longer protects its files.
    report = await files.collect_garbage(
        [], grace=timedelta(0), blob_grace=timedelta(0), now=later + timedelta(days=32)
    )
    assert await files.get(uuid.UUID(kept)) is None
    assert not files.storage.exists(kept_sha)


@pytest.mark.db
async def test_zip_export_with_the_files(
    app: FastAPI, client: httpx.AsyncClient, migrated: str, alice: Account
) -> None:
    services = _services(app)
    image = (await _upload(client, alice, name="Été (1).png")).json()["id"]
    missing = str(uuid.uuid4())  # cited, but not uploaded yet
    page = await attach_page(migrated, alice.workspace_id)
    doc = _page_doc(
        {
            "type": "image",
            "attrs": {"fileId": image, "name": "Été (1).png", "alt": "Plage"},
            "content": [{"type": "text", "text": "Au bord de la mer"}],
        },
        {"type": "file", "attrs": {"fileId": missing, "name": "notes.txt"}},
    )
    await services.store.append(page, doc.get_update())
    response = await client.get(f"/api/v1/pages/{page}/archive", headers=alice.headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    path = export_path(image, "Été (1).png")
    assert sorted(archive.namelist()) == sorted(["test.md", path])
    assert archive.read(path) == PNG
    markdown = archive.read("test.md").decode()
    assert f"![Plage]({path})\n\nAu bord de la mer" in markdown
    assert f"[notes.txt]({export_path(missing, 'notes.txt')})" in markdown


@pytest.mark.db
@pytest.mark.parametrize(
    ("title", "entry"),
    [
        ("..\\..\\evil", "Untitled..-..-evil.md"),
        ("..", "Untitled.md"),
        ("C:\\Windows\\win.ini", "C--Windows-win.ini.md"),
        ("a\x01b\x1fc/d", "a-b-c-d.md"),
    ],
)
async def test_page_archive_entry_stays_in_the_root(
    client: httpx.AsyncClient, migrated: str, alice: Account, title: str, entry: str
) -> None:
    """The Markdown entry is named like the workspace export's files (#208)."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    page = await attach_page(migrated, alice.workspace_id)
    engine = create_async_engine(migrated)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE pages SET title = :t WHERE id = :id"), {"t": title, "id": page}
        )
    await engine.dispose()
    response = await client.get(f"/api/v1/pages/{page}/archive", headers=alice.headers)
    assert response.status_code == 200, response.text
    names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
    assert names == [entry]
    assert all("/" not in n and "\\" not in n and not n.startswith(".") for n in names)
