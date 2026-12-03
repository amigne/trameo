"""Synchro de bout en bout : vrai serveur, vraie base, clients Yjs (pycrdt)."""

import asyncio
import uuid

import pytest
from pycrdt import Doc, Map, Text
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from tests.conftest import Account, MakeAccount, attach_page
from tests.yclient import YClient, eventually
from trameo.sync.hub import SNAPSHOT_EVERY
from trameo.sync.protocol import SyncStep, encode_sync, encode_var_string

pytestmark = pytest.mark.db


async def count_rows(database_url: str, table: str, doc_id: str) -> int:
    engine = create_async_engine(database_url)
    async with engine.connect() as conn:
        result = await conn.execute(
            text(f"SELECT count(*) FROM {table} WHERE doc_id = :d"),  # noqa: S608 - table fixe
            {"d": doc_id},
        )
        value = int(result.scalar_one())
    await engine.dispose()
    return value


async def test_deux_clients_convergent(server_url: str, migrated: str, alice: Account) -> None:
    doc_id = await attach_page(migrated, alice.workspace_id)
    h = alice.headers
    async with (
        YClient(server_url, doc_id, headers=h) as alice_dev,
        YClient(server_url, doc_id, headers=h) as bob,
    ):
        alice_dev.text.insert(0, "Bonjour")
        await eventually(lambda: str(bob.text) == "Bonjour")
        bob.text.insert(len(bob.text), " à tous")
        await eventually(lambda: str(alice_dev.text) == "Bonjour à tous")


async def test_contenu_persiste_apres_deconnexion(
    server_url: str, migrated: str, alice: Account
) -> None:
    doc_id = await attach_page(migrated, alice.workspace_id)
    h = alice.headers
    async with YClient(server_url, doc_id, headers=h) as device:
        device.text.insert(0, "Écrit puis fermé")
        await asyncio.sleep(0.3)  # laisse le serveur enregistrer
    # Plus personne n'est abonné : le serveur a libéré le document, il le relit en base.
    async with YClient(server_url, doc_id, headers=h) as carol:
        await eventually(lambda: str(carol.text) == "Écrit puis fermé")
    assert await count_rows(migrated, "doc_updates", doc_id) >= 1


async def test_modifications_hors_ligne_fusionnees(
    server_url: str, migrated: str, alice: Account
) -> None:
    """Deux appareils modifient la même page sans réseau, puis se reconnectent."""
    doc_id = await attach_page(migrated, alice.workspace_id)
    h = alice.headers
    async with YClient(server_url, doc_id, headers=h) as device:
        device.text.insert(0, "Liste :")
        await asyncio.sleep(0.3)  # laisse le serveur enregistrer

    # Chacun repart de l'état synchronisé, puis travaille hors ligne.
    base = Doc()
    async with YClient(server_url, doc_id, base, headers=h) as tmp:
        await eventually(lambda: str(tmp.text) == "Liste :")
    snapshot = base.get_update()

    doc_a, doc_b = Doc(), Doc()
    doc_a.apply_update(snapshot)
    doc_b.apply_update(snapshot)
    text_a, text_b = doc_a.get("content", type=Text), doc_b.get("content", type=Text)
    text_a.insert(len(text_a), " pommes")
    text_b.insert(0, "Courses. ")

    async with (
        YClient(server_url, doc_id, doc_a, headers=h) as a,
        YClient(server_url, doc_id, doc_b, headers=h) as b,
    ):
        expected = "Courses. Liste : pommes"
        await eventually(lambda: str(a.text) == expected and str(b.text) == expected)


async def test_instantane_puis_rechargement(server_url: str, migrated: str, alice: Account) -> None:
    doc_id = await attach_page(migrated, alice.workspace_id)
    h = alice.headers
    async with YClient(server_url, doc_id, headers=h) as device:
        for i in range(SNAPSHOT_EVERY + 5):
            device.text.insert(len(device.text), f"{i % 10}")
        await asyncio.sleep(0.5)
    await eventually_async_rows(migrated, doc_id)
    async with YClient(server_url, doc_id, headers=h) as bob:
        await eventually(lambda: len(bob.text) == SNAPSHOT_EVERY + 5)


async def eventually_async_rows(database_url: str, doc_id: str) -> None:
    for _ in range(100):
        if await count_rows(database_url, "doc_snapshots", doc_id) >= 1:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("aucun instantané écrit")


async def test_trame_invalide_ferme_la_connexion(server_url: str, alice: Account) -> None:
    async with connect(server_url, additional_headers=alice.headers) as ws:
        await ws.send(encode_var_string("page") + b"\x07")
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 1002


async def test_mise_a_jour_sans_abonnement_refusee(
    server_url: str, migrated: str, alice: Account
) -> None:
    doc = Doc()
    doc.get("content", type=Text).insert(0, "intrus")
    doc_id = await attach_page(migrated, alice.workspace_id)
    async with connect(server_url, additional_headers=alice.headers) as ws:
        await ws.send(encode_sync(doc_id, SyncStep.UPDATE, doc.get_update()))
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 1002


async def test_mise_a_jour_corrompue_refusee(
    server_url: str, migrated: str, alice: Account
) -> None:
    doc_id = await attach_page(migrated, alice.workspace_id)
    async with connect(server_url, additional_headers=alice.headers) as ws:
        await ws.send(encode_sync(doc_id, SyncStep.STEP1, Doc().get_state()))
        await ws.recv()  # STEP2
        await ws.recv()  # STEP1 du serveur
        await ws.send(encode_sync(doc_id, SyncStep.UPDATE, b"\x01\x02garbage"))
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 1002


# --- Droits -------------------------------------------------------------------


async def closed_code(ws: object) -> int | None:
    with pytest.raises(ConnectionClosed) as info:
        await ws.recv()  # type: ignore[attr-defined]
    return info.value.rcvd.code if info.value.rcvd is not None else None


async def test_connexion_sans_session_refusee(server_url: str) -> None:
    async with connect(server_url) as ws:
        assert await closed_code(ws) == 4401
    async with connect(server_url, additional_headers={"Cookie": "trameo_session=faux"}) as ws:
        assert await closed_code(ws) == 4401


async def test_autre_generation_refusee_avant_toute_trame(server_url: str, alice: Account) -> None:
    # ADR 0019: a device of an earlier timeline (or an old client) pushes nothing.
    base, current = server_url.split("?generation=")
    for url in (base, f"{base}?generation=00000000-0000-0000-0000-000000000000"):
        async with connect(url, additional_headers=alice.headers) as ws:
            with pytest.raises(ConnectionClosed) as info:
                await ws.recv()
            assert info.value.rcvd is not None
            assert (info.value.rcvd.code, info.value.rcvd.reason) == (4410, current)
    async with connect(server_url, additional_headers=alice.headers) as ws:
        await ws.send(bytes([0xFF]))
        assert await closed_code(ws) == 1002


async def test_origine_etrangere_refusee(server_url: str, alice: Account) -> None:
    headers = {**alice.headers, "Origin": "https://pirate.exemple"}
    with pytest.raises(Exception, match="403"):
        async with connect(server_url, additional_headers=headers):
            pass


async def test_espace_d_un_autre_refuse_sans_fermer(
    server_url: str, migrated: str, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    foreign_page = await attach_page(migrated, bob.workspace_id)
    mine = await attach_page(migrated, alice.workspace_id)
    async with YClient(server_url, bob.root_doc_id, headers=alice.headers, wait=False) as root:
        await eventually(lambda: root.denied == ["read"])
        # La connexion reste ouverte et sert les documents autorisés.
        assert root.ws is not None
        await root.ws.send(encode_sync(foreign_page, SyncStep.STEP1, Doc().get_state()))
        await root.ws.send(encode_sync(mine, SyncStep.STEP1, Doc().get_state()))
        await eventually(lambda: root.denied == ["read", "read"])
    async with YClient(server_url, "bienvenue", headers=alice.headers, wait=False) as legacy:
        await eventually(lambda: legacy.denied == ["read"])


async def test_lecteur_ne_peut_pas_ecrire(
    server_url: str, migrated: str, admin: Account, make_account: MakeAccount, client: object
) -> None:
    import httpx

    assert isinstance(client, httpx.AsyncClient)
    shared = await client.post(
        "/api/v1/workspaces", headers=admin.headers, json={"name": "Partagé"}
    )
    workspace_id = shared.json()["id"]
    viewer = await make_account(workspace_id, "viewer")
    page = await attach_page(migrated, workspace_id)
    async with YClient(server_url, page, headers=admin.headers) as owner:
        owner.text.insert(0, "Texte du propriétaire")
        async with YClient(server_url, page, headers=viewer.headers) as reader:
            await eventually(lambda: str(reader.text) == "Texte du propriétaire")
            reader.text.insert(0, "Vandale ")
            await eventually(lambda: reader.denied == ["write"])
            await asyncio.sleep(0.2)
            assert str(owner.text) == "Texte du propriétaire"


async def test_page_creee_hors_ligne_attend_son_arbre(server_url: str, alice: Account) -> None:
    """La page arrive avant l'arbre qui la contient : l'abonnement attend, puis aboutit."""
    page_id = str(uuid.uuid4())
    h = alice.headers
    async with YClient(server_url, page_id, headers=h, wait=False) as page:
        page.text.insert(0, "Écrit hors ligne")
        await asyncio.sleep(0.3)
        assert not page.synced.is_set()
        assert page.denied == []
        async with YClient(server_url, alice.root_doc_id, headers=h) as root:
            root.doc.get("pages", type=Map)[page_id] = Map(
                {"parent": None, "order": "z0", "title": Text("Hors ligne"), "trashedAt": None}
            )
            await asyncio.wait_for(page.synced.wait(), timeout=5)
    async with YClient(server_url, page_id, headers=h) as again:
        await eventually(lambda: str(again.text) == "Écrit hors ligne")


async def test_retrait_d_un_membre_ferme_sa_synchro(
    server_url: str, migrated: str, admin: Account, make_account: MakeAccount
) -> None:
    import httpx

    # On passe par le même processus que la synchro : c'est lui qui ferme les connexions.
    base = server_url.replace("ws://", "http://").split("/sync")[0]
    async with httpx.AsyncClient(base_url=base, headers=admin.headers) as http:
        shared = await http.post("/api/v1/workspaces", json={"name": "Équipe"})
        workspace_id = shared.json()["id"]
        member = await make_account(workspace_id, "editor")
        page = await attach_page(migrated, workspace_id)
        async with YClient(server_url, page, headers=member.headers) as device:
            assert device.ws is not None
            removed = await http.delete(
                f"/api/v1/workspaces/{workspace_id}/members/{member.user_id}"
            )
            assert removed.status_code == 204
            await asyncio.wait_for(device.ws.wait_closed(), timeout=5)
            assert device.ws.close_code == 4409
        # À la reconnexion, la page est refusée.
        async with YClient(server_url, page, headers=member.headers, wait=False) as again:
            await eventually(lambda: again.denied == ["read"])


async def test_purged_page_id_cannot_be_claimed_by_another_workspace(
    server_url: str, alice: Account, make_account: MakeAccount
) -> None:
    """A page deleted for good keeps its content: its id stays Alice's workspace's."""
    page_id = str(uuid.uuid4())
    async with YClient(server_url, alice.root_doc_id, headers=alice.headers) as root:
        pages = root.doc.get("pages", type=Map)
        pages[page_id] = Map(
            {"parent": None, "order": "z1", "title": Text("Secret"), "trashedAt": None}
        )
        async with YClient(server_url, page_id, headers=alice.headers) as page:
            page.text.insert(0, "Contenu confidentiel")
            await asyncio.sleep(0.3)
        del pages[page_id]  # emptied trash
        await asyncio.sleep(0.6)

    bob = await make_account()
    async with YClient(server_url, bob.root_doc_id, headers=bob.headers) as root:
        root.doc.get("pages", type=Map)[page_id] = Map(
            {"parent": None, "order": "a0", "title": Text("Volée"), "trashedAt": None}
        )
        await asyncio.sleep(0.6)
        async with YClient(server_url, page_id, headers=bob.headers, wait=False) as stolen:
            await eventually(lambda: stolen.denied == ["read"])
            assert str(stolen.text) == ""

    base = server_url.replace("ws://", "http://").split("/sync")[0]
    import httpx

    async with httpx.AsyncClient(base_url=base, headers=bob.headers) as http:
        listed = await http.get(f"/api/v1/workspaces/{bob.workspace_id}/pages")
        assert page_id not in {p["id"] for p in listed.json()}
        assert (await http.get(f"/api/v1/pages/{page_id}/markdown")).status_code == 404
    # Alice's workspace still owns it.
    async with YClient(server_url, page_id, headers=alice.headers) as again:
        await eventually(lambda: str(again.text) == "Contenu confidentiel")
