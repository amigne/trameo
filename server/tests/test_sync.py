"""Synchro de bout en bout : vrai serveur, vraie base, clients Yjs (pycrdt)."""

import asyncio
import uuid

import pytest
from pycrdt import Doc, Text
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from tests.yclient import YClient, eventually
from trameo.sync.hub import SNAPSHOT_EVERY
from trameo.sync.protocol import SyncStep, encode_sync, encode_var_string

pytestmark = pytest.mark.db


def new_doc_id() -> str:
    return f"test-{uuid.uuid4().hex[:12]}"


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


async def test_deux_clients_convergent(server_url: str) -> None:
    doc_id = new_doc_id()
    async with YClient(server_url, doc_id) as alice, YClient(server_url, doc_id) as bob:
        alice.text.insert(0, "Bonjour")
        await eventually(lambda: str(bob.text) == "Bonjour")
        bob.text.insert(len(bob.text), " à tous")
        await eventually(lambda: str(alice.text) == "Bonjour à tous")


async def test_contenu_persiste_apres_deconnexion(server_url: str, migrated: str) -> None:
    doc_id = new_doc_id()
    async with YClient(server_url, doc_id) as alice:
        alice.text.insert(0, "Écrit puis fermé")
        await asyncio.sleep(0.3)  # laisse le serveur enregistrer
    # Plus personne n'est abonné : le serveur a libéré le document, il le relit en base.
    async with YClient(server_url, doc_id) as carol:
        await eventually(lambda: str(carol.text) == "Écrit puis fermé")
    assert await count_rows(migrated, "doc_updates", doc_id) >= 1


async def test_modifications_hors_ligne_fusionnees(server_url: str) -> None:
    """Deux appareils modifient la même page sans réseau, puis se reconnectent."""
    doc_id = new_doc_id()
    async with YClient(server_url, doc_id) as alice:
        alice.text.insert(0, "Liste :")
        await asyncio.sleep(0.3)  # laisse le serveur enregistrer

    # Chacun repart de l'état synchronisé, puis travaille hors ligne.
    base = Doc()
    async with YClient(server_url, doc_id, base) as tmp:
        await eventually(lambda: str(tmp.text) == "Liste :")
    snapshot = base.get_update()

    doc_a, doc_b = Doc(), Doc()
    doc_a.apply_update(snapshot)
    doc_b.apply_update(snapshot)
    text_a, text_b = doc_a.get("content", type=Text), doc_b.get("content", type=Text)
    text_a.insert(len(text_a), " pommes")
    text_b.insert(0, "Courses. ")

    async with YClient(server_url, doc_id, doc_a) as a, YClient(server_url, doc_id, doc_b) as b:
        expected = "Courses. Liste : pommes"
        await eventually(lambda: str(a.text) == expected and str(b.text) == expected)


async def test_instantane_puis_rechargement(server_url: str, migrated: str) -> None:
    doc_id = new_doc_id()
    async with YClient(server_url, doc_id) as alice:
        for i in range(SNAPSHOT_EVERY + 5):
            alice.text.insert(len(alice.text), f"{i % 10}")
        await asyncio.sleep(0.5)
    await eventually_async_rows(migrated, doc_id)
    async with YClient(server_url, doc_id) as bob:
        await eventually(lambda: len(bob.text) == SNAPSHOT_EVERY + 5)


async def eventually_async_rows(database_url: str, doc_id: str) -> None:
    for _ in range(100):
        if await count_rows(database_url, "doc_snapshots", doc_id) >= 1:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("aucun instantané écrit")


async def test_trame_invalide_ferme_la_connexion(server_url: str) -> None:
    async with connect(server_url) as ws:
        await ws.send(encode_var_string("page") + b"\x07")
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 1002


async def test_mise_a_jour_sans_abonnement_refusee(server_url: str) -> None:
    doc = Doc()
    doc.get("content", type=Text).insert(0, "intrus")
    async with connect(server_url) as ws:
        await ws.send(encode_sync(new_doc_id(), SyncStep.UPDATE, doc.get_update()))
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 1002


async def test_mise_a_jour_corrompue_refusee(server_url: str) -> None:
    doc_id = new_doc_id()
    async with connect(server_url) as ws:
        await ws.send(encode_sync(doc_id, SyncStep.STEP1, Doc().get_state()))
        await ws.recv()  # STEP2
        await ws.recv()  # STEP1 du serveur
        await ws.send(encode_sync(doc_id, SyncStep.UPDATE, b"\x01\x02garbage"))
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 1002
