"""Fichiers joints : envoi, lecture, références depuis les pages, ménage, export (ADR 0008)."""

import io
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, XmlFragment

from tests.conftest import Account, MakeAccount, attach_page
from trameo.api.bootstrap import Services, page_file_ids
from trameo.api.v1.files import content_disposition
from trameo.blocks import collect_file_ids, export_path, write_fragment
from trameo.files import clean_media_type, clean_name, is_inline

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


# --- Sans base ------------------------------------------------------------------


def test_chemin_d_export_identique_au_client() -> None:
    file_id = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
    assert export_path(file_id, "Photo de vacances (1).jpg") == (
        "fichiers/0f1e2d3c-Photo-de-vacances--1-.jpg"
    )
    assert export_path(file_id, "") == "fichiers/0f1e2d3c-fichier"
    assert export_path(file_id, "a/b\\c:d*e?f#g%h[i]") == "fichiers/0f1e2d3c-a-b-c-d-e-f-g-h-i-"
    assert export_path(file_id, "Été.pdf") == "fichiers/0f1e2d3c-Été.pdf"


def test_releve_des_fichiers_cites() -> None:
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


def test_noms_et_types_nettoyes() -> None:
    assert clean_name("  ../secret\x00.txt ") == "..-secret.txt"
    assert clean_name("") == "fichier"
    assert clean_name("é" * 300) == "é" * 255
    assert clean_media_type("Image/PNG; charset=x") == "image/png"
    assert clean_media_type("text/html<script>") == "application/octet-stream"
    assert clean_media_type(None) == "application/octet-stream"
    for media in ("image/png", "video/webm", "audio/ogg", "application/pdf"):
        assert is_inline(media)
    for media in ("text/html", "application/xhtml+xml", "text/plain"):
        assert not is_inline(media)


def test_nom_de_fichier_dans_l_en_tete() -> None:
    assert content_disposition("inline", 'Été "1".png') == (
        "inline; filename=\"_t_ _1_.png\"; filename*=UTF-8''%C3%89t%C3%A9%20%221%22.png"
    )


# --- Avec base ------------------------------------------------------------------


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
async def test_envoi_rejouable_et_conflits(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    file_id = str(uuid.uuid4())
    first = await _upload(client, alice, file_id=file_id)
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["name"] == "image.png"
    assert body["media_type"] == "image/png"
    assert body["size"] == len(PNG)
    # Rejoué après une coupure : même réponse, sans doublon.
    again = await _upload(client, alice, file_id=file_id)
    assert again.status_code == 200
    assert again.json()["id"] == file_id
    # Autre contenu sous le même identifiant : refusé.
    other = await _upload(client, alice, content=b"autre", file_id=file_id)
    assert other.status_code == 409
    # Même identifiant dans un autre espace : refusé.
    bob = await make_account()
    assert (await _upload(client, bob, file_id=file_id)).status_code == 409
    # L'espace d'un autre : on ne révèle pas son existence.
    response = await client.put(_url(alice, str(uuid.uuid4())), headers=bob.headers, content=PNG)
    assert response.status_code == 404


@pytest.mark.db
async def test_lecteur_ne_peut_pas_envoyer(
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
async def test_taille_maximale(app: FastAPI, client: httpx.AsyncClient, alice: Account) -> None:
    files = _services(app).files
    files.max_size, previous = 10, files.max_size
    try:
        # Annoncée d'avance, puis découverte en cours de lecture (envoi par morceaux).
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
async def test_lecture_et_en_tetes_de_securite(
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
    # Téléchargement forcé.
    forced = await client.get(f"/api/v1/files/{image}?download=true", headers=alice.headers)
    assert forced.headers["content-disposition"].startswith("attachment;")
    # Cache : le contenu d'un identifiant ne change jamais.
    etag = response.headers["etag"]
    cached = await client.get(
        f"/api/v1/files/{image}", headers={**alice.headers, "If-None-Match": etag}
    )
    assert cached.status_code == 304
    # Lecture partielle (vidéos).
    part = await client.get(
        f"/api/v1/files/{image}", headers={**alice.headers, "Range": "bytes=0-3"}
    )
    assert part.status_code == 206
    assert part.content == PNG[:4]

    # Une page HTML ne s'affiche jamais : téléchargement, et isolée si on l'ouvre.
    html = (
        await _upload(client, alice, b"<script>alert(1)</script>", "text/html", "x.html")
    ).json()["id"]
    response = await client.get(f"/api/v1/files/{html}", headers=alice.headers)
    assert response.headers["content-disposition"].startswith("attachment;")
    assert "sandbox" in response.headers["content-security-policy"]

    # Le PDF s'affiche dans Trameo seulement, sans bac à sable (lecteur du navigateur).
    pdf = (await _upload(client, alice, b"%PDF-1.7", "application/pdf", "d.pdf")).json()["id"]
    response = await client.get(f"/api/v1/files/{pdf}", headers=alice.headers)
    assert response.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert response.headers["x-frame-options"] == "SAMEORIGIN"

    # Un autre compte ne le voit pas.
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
async def test_fichier_copie_dans_un_autre_espace_reste_lisible(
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
    # Alice colle le bloc dans une page de Bob (espace partagé, par exemple).
    page = await attach_page(migrated, bob.workspace_id)
    doc = _page_doc({"type": "image", "attrs": {"fileId": image, "name": "image.png"}})
    assert page_file_ids(doc) == {uuid.UUID(image)}
    await _project_refs(services, page, doc, uuid.UUID(alice.user_id))
    assert await services.files.page_refs(uuid.UUID(page)) == {uuid.UUID(image)}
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
    assert await services.files.page_refs(uuid.UUID(page)) == {uuid.UUID(image)}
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

    # Once Alice (who can read it) writes the page too, the citation is granted.
    await _project_refs(services, page, doc, uuid.UUID(alice.user_id))
    assert (await client.get(f"/api/v1/files/{image}", headers=bob.headers)).status_code == 200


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
async def test_menage_apres_le_delai(
    app: FastAPI, client: httpx.AsyncClient, migrated: str, alice: Account
) -> None:
    services = _services(app)
    files = services.files
    kept = (await _upload(client, alice, content=b"garde")).json()["id"]
    dropped = (await _upload(client, alice, content=b"jete")).json()["id"]
    shared = (await _upload(client, alice, content=b"garde")).json()["id"]  # même contenu
    page = uuid.UUID(await attach_page(migrated, alice.workspace_id))
    await files.replace_refs(page, uuid.UUID(alice.workspace_id), {uuid.UUID(kept)})
    live = await services.documents.all_page_ids()
    assert page in live
    now = datetime.now(UTC)

    await files.collect_garbage(live, grace=timedelta(days=30), blob_grace=timedelta(0), now=now)
    assert await files.get(uuid.UUID(dropped)) is not None  # marqué, pas encore supprimé

    # La page revient à lui (annulation) : la marque disparaît.
    await files.replace_refs(
        page, uuid.UUID(alice.workspace_id), {uuid.UUID(kept), uuid.UUID(dropped)}
    )
    await files.collect_garbage(live, grace=timedelta(days=30), blob_grace=timedelta(0), now=now)
    await files.replace_refs(page, uuid.UUID(alice.workspace_id), {uuid.UUID(kept)})
    later = now + timedelta(days=10)
    await files.collect_garbage(live, grace=timedelta(days=30), blob_grace=timedelta(0), now=later)
    assert await files.get(uuid.UUID(dropped)) is not None

    # 30 jours après la nouvelle marque : supprimé, contenu compris.
    dropped_sha = (await files.get(uuid.UUID(dropped))).sha256  # type: ignore[union-attr]
    report = await files.collect_garbage(
        live, grace=timedelta(days=30), blob_grace=timedelta(0), now=later + timedelta(days=31)
    )
    assert report.attachments >= 1
    assert await files.get(uuid.UUID(dropped)) is None
    assert not files.storage.exists(dropped_sha)
    assert await files.get(uuid.UUID(kept)) is not None
    # `shared` n'était dans aucune page : supprimé, mais son contenu sert encore à `kept`.
    assert await files.get(uuid.UUID(shared)) is None
    kept_sha = (await files.get(uuid.UUID(kept))).sha256  # type: ignore[union-attr]
    assert files.storage.exists(kept_sha)

    # Une page supprimée définitivement ne protège plus ses fichiers.
    report = await files.collect_garbage(
        [], grace=timedelta(0), blob_grace=timedelta(0), now=later + timedelta(days=32)
    )
    assert await files.get(uuid.UUID(kept)) is None
    assert not files.storage.exists(kept_sha)


@pytest.mark.db
async def test_export_zip_avec_les_fichiers(
    app: FastAPI, client: httpx.AsyncClient, migrated: str, alice: Account
) -> None:
    services = _services(app)
    image = (await _upload(client, alice, name="Été (1).png")).json()["id"]
    missing = str(uuid.uuid4())  # cité, mais pas encore envoyé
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
