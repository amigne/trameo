"""Deleting a shared workspace, restoring it, erasing it for good (#42)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from fastapi import FastAPI
from sqlalchemy import text

from tests.conftest import Account, MakeAccount, attach_page
from trameo.identity import SessionUser
from trameo.jobs.workspaces import erase_deleted_workspaces, erase_workspace


async def shared(client: httpx.AsyncClient, owner: Account, name: str = "Projet") -> dict[str, Any]:
    response = await client.post("/api/v1/workspaces", headers=owner.headers, json={"name": name})
    assert response.status_code == 201, response.text
    return dict(response.json())


async def add(
    client: httpx.AsyncClient,
    owner: Account,
    workspace_id: str,
    member: Account,
    role: str = "editor",
) -> None:
    response = await client.post(
        f"/api/v1/workspaces/{workspace_id}/members",
        headers=owner.headers,
        json={"email": member.email, "role": role},
    )
    assert response.status_code == 201, response.text


async def listed(client: httpx.AsyncClient, account: Account) -> set[str]:
    response = await client.get("/api/v1/workspaces", headers=account.headers)
    assert response.status_code == 200, response.text
    return {w["id"] for w in response.json()}


async def deleted(client: httpx.AsyncClient, admin: Account) -> dict[str, dict[str, Any]]:
    response = await client.get("/api/v1/deleted-workspaces", headers=admin.headers)
    assert response.status_code == 200, response.text
    return {w["id"]: w for w in response.json()}


async def principal(app: FastAPI, account: Account) -> SessionUser:
    users = await app.state.services.identity.users_by_ids([UUID(account.user_id)])
    return SessionUser(users[UUID(account.user_id)], b"test")


async def test_only_an_owner_deletes_a_shared_workspace(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    bob, carol = await make_account(), await make_account()
    workspace = await shared(client, alice)
    await add(client, alice, workspace["id"], bob)
    url = f"/api/v1/workspaces/{workspace['id']}"

    editor = await client.delete(url, headers=bob.headers)
    assert editor.status_code == 403
    stranger = await client.delete(url, headers=carol.headers)
    assert stranger.status_code == 404
    personal = await client.delete(
        f"/api/v1/workspaces/{alice.workspace_id}", headers=alice.headers
    )
    assert personal.status_code == 400
    assert personal.json()["code"] == "personal_not_deleted"

    assert (await client.delete(url, headers=alice.headers)).status_code == 204
    again = await client.delete(url, headers=alice.headers)
    assert again.status_code == 404


async def test_members_lose_access_at_once(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    workspace = await shared(client, alice)
    await add(client, alice, workspace["id"], bob)
    page_id = await attach_page(
        app.state.services.engine.url.render_as_string(hide_password=False), workspace["id"]
    )
    authorize = app.state.services.authorizer
    bob_session = await principal(app, bob)
    assert await authorize(bob_session, workspace["root_doc_id"], "write") == "allow"
    assert await authorize(bob_session, page_id, "read") == "allow"

    assert (
        await client.delete(f"/api/v1/workspaces/{workspace['id']}", headers=alice.headers)
    ).status_code == 204

    for account in (alice, bob):
        assert workspace["id"] not in await listed(client, account)
        pages = await client.get(
            f"/api/v1/workspaces/{workspace['id']}/pages", headers=account.headers
        )
        assert pages.status_code == 404
        session = await principal(app, account)
        assert await authorize(session, workspace["root_doc_id"], "read") == "deny"
        assert await authorize(session, page_id, "read") == "deny"
    # Nobody may rename it or add members any more.
    renamed = await client.patch(
        f"/api/v1/workspaces/{workspace['id']}", headers=alice.headers, json={"name": "X"}
    )
    assert renamed.status_code == 404


async def test_an_administrator_restores_a_deleted_workspace(
    client: httpx.AsyncClient, admin: Account, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    workspace = await shared(client, alice, "Atelier")
    await add(client, alice, workspace["id"], bob, "viewer")
    await client.delete(f"/api/v1/workspaces/{workspace['id']}", headers=alice.headers)

    forbidden = await client.get("/api/v1/deleted-workspaces", headers=alice.headers)
    assert forbidden.status_code == 403
    found = (await deleted(client, admin))[workspace["id"]]
    assert found["name"] == "Atelier"
    assert found["deleted_by"] == {"name": "Testeur", "email": alice.email}
    erased_at = datetime.fromisoformat(found["erased_at"])
    deleted_at = datetime.fromisoformat(found["deleted_at"])
    assert erased_at - deleted_at == timedelta(days=30)

    url = f"/api/v1/deleted-workspaces/{workspace['id']}/restore"
    assert (await client.post(url, headers=alice.headers)).status_code == 403
    assert (await client.post(url, headers=admin.headers)).status_code == 204
    assert (await client.post(url, headers=admin.headers)).status_code == 404

    assert workspace["id"] not in await deleted(client, admin)
    assert workspace["id"] in await listed(client, alice)
    assert workspace["id"] in await listed(client, bob)
    # The administrator was not a member and does not become one: an owner remains.
    assert workspace["id"] not in await listed(client, admin)
    members = await client.get(
        f"/api/v1/workspaces/{workspace['id']}/members", headers=alice.headers
    )
    assert {(m["email"], m["role"]) for m in members.json()} == {
        (alice.email, "owner"),
        (bob.email, "viewer"),
    }


async def test_restoring_without_owner_left_makes_the_administrator_owner(
    client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    owner, bob = await make_account(), await make_account()
    workspace = await shared(client, owner)
    await add(client, owner, workspace["id"], bob)
    await client.delete(f"/api/v1/workspaces/{workspace['id']}", headers=owner.headers)
    # The owner's account is deleted meanwhile.
    gone = await client.delete(f"/api/v1/users/{owner.user_id}", headers=admin.headers)
    assert gone.status_code == 204, gone.text
    assert (await deleted(client, admin))[workspace["id"]]["deleted_by"] is None

    restored = await client.post(
        f"/api/v1/deleted-workspaces/{workspace['id']}/restore", headers=admin.headers
    )
    assert restored.status_code == 204
    members = await client.get(
        f"/api/v1/workspaces/{workspace['id']}/members", headers=admin.headers
    )
    assert {(m["email"], m["role"]) for m in members.json()} == {
        (admin.email, "owner"),
        (bob.email, "editor"),
    }


async def count(app: FastAPI, sql: str, **params: object) -> int:
    async with app.state.services.engine.connect() as conn:
        return int((await conn.execute(text(sql), params)).scalar_one())


async def test_a_workspace_being_erased_is_not_restored(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    """Even when the erasure was cut short; it ends on the next run (#897)."""
    services = app.state.services
    workspace = await shared(client, alice, "Half erased")
    await client.delete(f"/api/v1/workspaces/{workspace['id']}", headers=alice.headers)
    assert await services.workspaces.start_erasing(UUID(workspace["id"]), datetime.now(UTC))

    path = f"/api/v1/deleted-workspaces/{workspace['id']}/restore"
    assert (await client.post(path, headers=admin.headers)).status_code == 404
    assert workspace["id"] not in await deleted(client, admin)
    later = datetime.now(UTC) + timedelta(days=31)
    grace = timedelta(days=30)
    assert await erase_deleted_workspaces(services.engine, services.files, grace=grace, now=later)
    assert await count(app, "SELECT count(*) FROM workspaces WHERE id = :w", w=workspace["id"]) == 0


async def test_a_workspace_restored_meanwhile_is_not_erased(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    services = app.state.services
    workspace = await shared(client, alice, "Restored")
    await client.delete(f"/api/v1/workspaces/{workspace['id']}", headers=alice.headers)
    path = f"/api/v1/deleted-workspaces/{workspace['id']}/restore"
    assert (await client.post(path, headers=admin.headers)).status_code == 204
    now = datetime.now(UTC)
    assert not await erase_workspace(services.engine, services.files, UUID(workspace["id"]), now)
    mine = await client.get("/api/v1/workspaces", headers=alice.headers)
    assert workspace["id"] in [w["id"] for w in mine.json()]


async def test_a_deleted_workspace_is_erased_after_the_delay(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    services = app.state.services
    workspace = await shared(client, alice, "Éphémère")
    page_id = await attach_page(
        services.engine.url.render_as_string(hide_password=False), workspace["id"]
    )
    await services.store.append(page_id, b"\x00\x00")
    await services.store.append(workspace["root_doc_id"], b"\x00\x00")
    # A comment on the page (ADR 0031).
    posted = await client.post(
        f"/api/v1/pages/{page_id}/comments", headers=alice.headers, json={"text": "Note"}
    )
    assert posted.status_code == 201, posted.text
    await services.comment_projector.flush()
    await client.delete(f"/api/v1/workspaces/{workspace['id']}", headers=alice.headers)

    grace = timedelta(days=30)
    await erase_deleted_workspaces(services.engine, services.files, grace=grace)
    assert workspace["id"] in await deleted(client, admin)
    assert await count(app, "SELECT count(*) FROM pages WHERE id = :p", p=page_id) == 1

    later = datetime.now(UTC) + timedelta(days=31)
    assert await erase_deleted_workspaces(services.engine, services.files, grace=grace, now=later)
    assert workspace["id"] not in await deleted(client, admin)
    assert await count(app, "SELECT count(*) FROM workspaces WHERE id = :w", w=workspace["id"]) == 0
    assert await count(app, "SELECT count(*) FROM pages WHERE id = :p", p=page_id) == 0
    assert (
        await count(
            app,
            "SELECT count(*) FROM doc_updates WHERE doc_id IN (:p, :r, :c)",
            p=page_id,
            r=workspace["root_doc_id"],
            c=f"comments-{page_id}",
        )
        == 0
    )
    assert await count(app, "SELECT count(*) FROM comment_index WHERE page_id = :p", p=page_id) == 0
    assert (
        await count(
            app, "SELECT count(*) FROM acl_entries WHERE resource_id = :w", w=workspace["id"]
        )
        == 0
    )
    # The page id stays reserved: no other workspace may claim it.
    assert await services.documents.page_owner(UUID(page_id)) is not None
    restore = await client.post(
        f"/api/v1/deleted-workspaces/{workspace['id']}/restore", headers=admin.headers
    )
    assert restore.status_code == 404
