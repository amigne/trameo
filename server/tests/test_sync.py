"""End-to-end sync: real server, real database, Yjs clients (pycrdt)."""

import asyncio
import contextlib
import uuid

import pytest
from pycrdt import Doc, Map, Text
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from tests.conftest import Account, MakeAccount, attach_page
from tests.yclient import YClient, eventually
from trameo.api.sync import MAX_CONNECTIONS_PER_ACCOUNT
from trameo.sync.hub import SNAPSHOT_EVERY
from trameo.sync.protocol import (
    MAX_AWARENESS_BYTES,
    SyncStep,
    encode_awareness,
    encode_sync,
    encode_var_string,
)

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


async def test_two_clients_converge(server_url: str, migrated: str, alice: Account) -> None:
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


async def test_content_persists_after_disconnection(
    server_url: str, migrated: str, alice: Account
) -> None:
    doc_id = await attach_page(migrated, alice.workspace_id)
    h = alice.headers
    async with YClient(server_url, doc_id, headers=h) as device:
        device.text.insert(0, "Écrit puis fermé")
        await asyncio.sleep(0.3)  # let the server store it
    # Nobody is subscribed any more: the server freed the document and reads it back.
    async with YClient(server_url, doc_id, headers=h) as carol:
        await eventually(lambda: str(carol.text) == "Écrit puis fermé")
    assert await count_rows(migrated, "doc_updates", doc_id) >= 1


async def test_offline_changes_merged(server_url: str, migrated: str, alice: Account) -> None:
    """Two devices change the same page without network, then reconnect."""
    doc_id = await attach_page(migrated, alice.workspace_id)
    h = alice.headers
    async with YClient(server_url, doc_id, headers=h) as device:
        device.text.insert(0, "Liste :")
        await asyncio.sleep(0.3)  # let the server store it

    # Each starts from the synced state, then works offline.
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


async def test_snapshot_then_reload(server_url: str, migrated: str, alice: Account) -> None:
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
    raise AssertionError("no snapshot written")


async def test_invalid_frame_closes_the_connection(server_url: str, alice: Account) -> None:
    async with connect(server_url, additional_headers=alice.headers) as ws:
        await ws.send(encode_var_string("page") + b"\x07")
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 1002


async def test_update_without_subscription_is_refused(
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


async def test_corrupted_update_is_refused(server_url: str, migrated: str, alice: Account) -> None:
    doc_id = await attach_page(migrated, alice.workspace_id)
    async with connect(server_url, additional_headers=alice.headers) as ws:
        await ws.send(encode_sync(doc_id, SyncStep.STEP1, Doc().get_state()))
        await ws.recv()  # STEP2
        await ws.recv()  # the server's STEP1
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


async def test_connection_without_session_is_refused(server_url: str) -> None:
    async with connect(server_url) as ws:
        assert await closed_code(ws) == 4401
    async with connect(server_url, additional_headers={"Cookie": "trameo_session=faux"}) as ws:
        assert await closed_code(ws) == 4401


async def test_other_generation_refused_before_any_frame(server_url: str, alice: Account) -> None:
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


async def test_foreign_origin_is_refused(server_url: str, alice: Account) -> None:
    headers = {**alice.headers, "Origin": "https://pirate.exemple"}
    with pytest.raises(Exception, match="403"):
        async with connect(server_url, additional_headers=headers):
            pass


async def test_another_users_workspace_refused_without_closing(
    server_url: str, migrated: str, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    foreign_page = await attach_page(migrated, bob.workspace_id)
    mine = await attach_page(migrated, alice.workspace_id)
    async with YClient(server_url, bob.root_doc_id, headers=alice.headers, wait=False) as root:
        await eventually(lambda: root.denied == ["read"])
        # The connection stays open and serves the authorized documents.
        assert root.ws is not None
        await root.ws.send(encode_sync(foreign_page, SyncStep.STEP1, Doc().get_state()))
        await root.ws.send(encode_sync(mine, SyncStep.STEP1, Doc().get_state()))
        await eventually(lambda: root.denied == ["read", "read"])
    async with YClient(server_url, "bienvenue", headers=alice.headers, wait=False) as legacy:
        await eventually(lambda: legacy.denied == ["read"])


async def test_reader_cannot_write(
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


async def test_page_created_offline_waits_for_its_tree(server_url: str, alice: Account) -> None:
    """The page arrives before the tree that holds it: the subscription waits, then succeeds."""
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


async def test_removing_a_member_closes_their_sync(
    server_url: str, migrated: str, admin: Account, make_account: MakeAccount
) -> None:
    import httpx

    # Go through the same process as sync: it is the one that closes the connections.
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
        # On reconnection, the page is refused.
        async with YClient(server_url, page, headers=member.headers, wait=False) as again:
            await eventually(lambda: again.denied == ["read"])


async def test_purged_page_id_cannot_be_claimed_by_another_workspace(
    server_url: str, alice: Account, make_account: MakeAccount
) -> None:
    """A page deleted for good keeps its content: its id stays Alice's workspace's, even
    when it is deleted before the tree projection runs (#192)."""
    import httpx

    base = server_url.replace("ws://", "http://").split("/sync")[0]
    page_id = str(uuid.uuid4())
    async with YClient(server_url, alice.root_doc_id, headers=alice.headers) as root:
        pages = root.doc.get("pages", type=Map)
        pages[page_id] = Map(
            {"parent": None, "order": "z1", "title": Text("Secret"), "trashedAt": None}
        )
        async with YClient(server_url, page_id, headers=alice.headers) as page:
            page.text.insert(0, "Contenu confidentiel")
            # The content has reached the server once another device receives it.
            async with YClient(server_url, page_id, headers=alice.headers) as other:
                await eventually(lambda: str(other.text) == "Contenu confidentiel")
        # Emptied trash, at once: no wait for the projection of the tree.
        del pages[page_id]
        async with httpx.AsyncClient(base_url=base, headers=alice.headers) as http:

            async def listed() -> set[str]:
                response = await http.get(f"/api/v1/workspaces/{alice.workspace_id}/pages")
                return {p["id"] for p in response.json()}

            async with asyncio.timeout(10):
                while page_id in await listed():  # noqa: ASYNC110 - polling the server
                    await asyncio.sleep(0.05)

    bob = await make_account()
    async with YClient(server_url, bob.root_doc_id, headers=bob.headers) as root:
        root.doc.get("pages", type=Map)[page_id] = Map(
            {"parent": None, "order": "a0", "title": Text("Volée"), "trashedAt": None}
        )
        async with YClient(server_url, page_id, headers=bob.headers, wait=False) as stolen:
            await eventually(lambda: stolen.denied == ["read"])
            assert str(stolen.text) == ""

    async with httpx.AsyncClient(base_url=base, headers=bob.headers) as http:
        listed_bob = await http.get(f"/api/v1/workspaces/{bob.workspace_id}/pages")
        assert page_id not in {p["id"] for p in listed_bob.json()}
        assert (await http.get(f"/api/v1/pages/{page_id}/markdown")).status_code == 404
    # Alice's workspace still owns it.
    async with YClient(server_url, page_id, headers=alice.headers) as again:
        await eventually(lambda: str(again.text) == "Contenu confidentiel")


async def test_oversized_awareness_closes_the_connection(server_url: str, alice: Account) -> None:
    """#206: an awareness update larger than presence needs is refused, not relayed."""
    async with connect(server_url, additional_headers=alice.headers) as ws:
        await ws.send(encode_awareness("page", b"x" * (MAX_AWARENESS_BYTES + 1)))
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 1002


async def test_connections_are_capped_per_account(server_url: str, alice: Account) -> None:
    """#463: an account holds a bounded number of sync connections."""
    async with contextlib.AsyncExitStack() as stack:
        for _ in range(MAX_CONNECTIONS_PER_ACCOUNT):
            ws = await stack.enter_async_context(
                connect(server_url, additional_headers=alice.headers)
            )
            await ws.send(encode_sync(alice.root_doc_id, SyncStep.STEP1, b"\x00"))
            await ws.recv()
        async with connect(server_url, additional_headers=alice.headers) as extra:
            assert await closed_code(extra) == 1013
    # Once they are closed, a new one is accepted.
    async with YClient(server_url, alice.root_doc_id, headers=alice.headers):
        pass
