"""Deleting one's own account (#43)."""

import httpx

from tests.conftest import PASSWORD, Account, MakeAccount
from tests.test_users import login
from tests.test_workspace_deletion import add, deleted, listed, shared


async def preview(client: httpx.AsyncClient, account: Account) -> dict[str, object]:
    response = await client.get("/api/v1/me/deletion", headers=account.headers)
    assert response.status_code == 200, response.text
    return dict(response.json())


async def delete_me(
    client: httpx.AsyncClient, account: Account, password: str = PASSWORD
) -> httpx.Response:
    return await client.request(
        "DELETE", "/api/v1/me", headers=account.headers, json={"password": password}
    )


async def test_deleting_ones_own_account(
    client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    alice, bob = await make_account(), await make_account()
    # A workspace alice shares the ownership of, one she is an editor of.
    together = await shared(client, bob, "Ensemble")
    await add(client, bob, together["id"], alice, "owner")
    edited = await shared(client, bob, "Lecture")
    await add(client, bob, edited["id"], alice)

    assert await preview(client, alice) == {
        "personal_workspace": {"id": alice.workspace_id, "name": "Testeur's workspace"},
        "left": [
            {"id": together["id"], "name": "Ensemble"},
            {"id": edited["id"], "name": "Lecture"},
        ],
        "owned": [],
        "last_admin": False,
    }

    wrong = await delete_me(client, alice, "pas le bon mot")
    assert wrong.status_code == 400
    assert wrong.json()["code"] == "wrong_password"
    assert (await client.get("/api/v1/workspaces", headers=alice.headers)).status_code == 200

    response = await delete_me(client, alice)
    assert response.status_code == 204, response.text
    assert (await client.get("/api/v1/workspaces", headers=alice.headers)).status_code == 401
    assert (await login(client, alice.email, PASSWORD)).status_code == 401
    users = (await client.get("/api/v1/users", headers=admin.headers)).json()
    assert alice.user_id not in {u["id"] for u in users}

    # She left the shared workspaces; her personal one is deleted, still restorable.
    for workspace in (together, edited):
        members = (
            await client.get(f"/api/v1/workspaces/{workspace['id']}/members", headers=bob.headers)
        ).json()
        assert [m["user_id"] for m in members] == [bob.user_id]
    assert alice.workspace_id in await deleted(client, admin)
    restored = await client.post(
        f"/api/v1/deleted-workspaces/{alice.workspace_id}/restore", headers=admin.headers
    )
    assert restored.status_code == 204, restored.text
    mine = {
        w["id"]: w for w in (await client.get("/api/v1/workspaces", headers=admin.headers)).json()
    }
    assert mine[alice.workspace_id]["personal"] is False
    assert mine[alice.workspace_id]["role"] == "owner"


async def test_shared_workspaces_owned_alone_come_first(
    client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    alice, bob = await make_account(), await make_account()
    alone = await shared(client, alice, "Seule")
    await add(client, alice, alone["id"], bob)

    assert (await preview(client, alice))["owned"] == [{"id": alone["id"], "name": "Seule"}]
    refused = await delete_me(client, alice)
    assert refused.status_code == 409
    assert refused.json()["code"] == "owned_workspaces"
    assert refused.json()["params"] == {"workspaces": "Seule"}
    assert alone["id"] in await listed(client, bob)
    assert (await client.get("/api/v1/workspaces", headers=alice.headers)).status_code == 200

    # Handed over to bob, the account can go.
    handed = await client.patch(
        f"/api/v1/workspaces/{alone['id']}/members/{bob.user_id}",
        headers=alice.headers,
        json={"role": "owner"},
    )
    assert handed.status_code == 200, handed.text
    assert (await preview(client, alice))["owned"] == []
    assert (await delete_me(client, alice)).status_code == 204
    assert alone["id"] in await listed(client, bob)


async def test_the_last_administrator_stays(
    client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    assert (await preview(client, admin))["last_admin"] is True
    refused = await delete_me(client, admin)
    assert refused.status_code == 409
    assert refused.json()["code"] == "last_admin"
    assert (await client.get("/api/v1/workspaces", headers=admin.headers)).status_code == 200

    # Another administrator may go while this one remains.
    other = await make_account()
    promoted = await client.patch(
        f"/api/v1/users/{other.user_id}", headers=admin.headers, json={"is_admin": True}
    )
    assert promoted.status_code == 200, promoted.text
    assert (await preview(client, other))["last_admin"] is False
    assert (await delete_me(client, other)).status_code == 204
