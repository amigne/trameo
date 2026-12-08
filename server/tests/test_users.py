"""Administration of the accounts of the instance (#39)."""

import httpx

from tests.conftest import PASSWORD, Account, MakeAccount
from trameo.api.security import COOKIE


def cookie(token: str) -> dict[str, str]:
    return {"Cookie": f"{COOKIE}={token}"}


async def login(client: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


async def account(client: httpx.AsyncClient, admin: Account, user_id: str) -> dict[str, object]:
    users = (await client.get("/api/v1/users", headers=admin.headers)).json()
    return next(u for u in users if u["id"] == user_id)


async def test_only_an_administrator_manages_accounts(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    target = f"/api/v1/users/{admin.user_id}"
    for method, url in [
        ("PATCH", target),
        ("POST", f"{target}/password"),
        ("GET", f"{target}/deletion"),
        ("DELETE", target),
    ]:
        response = await client.request(method, url, headers=alice.headers, json={})
        assert response.status_code == 403, (method, url)
    missing = await client.patch(
        "/api/v1/users/00000000-0000-7000-8000-000000000000",
        headers=admin.headers,
        json={"is_admin": True},
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "account_not_found"


async def test_making_and_removing_an_administrator(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    listed = await account(client, admin, alice.user_id)
    assert listed["is_admin"] is False
    assert listed["disabled"] is False
    assert listed["created_at"]

    promoted = await client.patch(
        f"/api/v1/users/{alice.user_id}", headers=admin.headers, json={"is_admin": True}
    )
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["is_admin"] is True
    # Effective at once, in the session already open.
    assert (await client.get("/api/v1/users", headers=alice.headers)).status_code == 200

    # An administrator can step down while another remains…
    stepped_down = await client.patch(
        f"/api/v1/users/{alice.user_id}", headers=alice.headers, json={"is_admin": False}
    )
    assert stepped_down.status_code == 200
    assert (await client.get("/api/v1/users", headers=alice.headers)).status_code == 403
    # …but the last one cannot.
    last = await client.patch(
        f"/api/v1/users/{admin.user_id}", headers=admin.headers, json={"is_admin": False}
    )
    assert last.status_code == 409
    assert last.json()["code"] == "last_admin"
    assert (await account(client, admin, admin.user_id))["is_admin"] is True


async def test_disabling_an_account(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    own = await client.patch(
        f"/api/v1/users/{admin.user_id}", headers=admin.headers, json={"disabled": True}
    )
    assert own.status_code == 400
    assert own.json()["code"] == "own_account"

    disabled = await client.patch(
        f"/api/v1/users/{alice.user_id}", headers=admin.headers, json={"disabled": True}
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["disabled"] is True
    assert (await client.get("/api/v1/workspaces", headers=alice.headers)).status_code == 401
    refused = await login(client, alice.email, PASSWORD)
    assert refused.status_code == 403
    assert refused.json()["code"] == "account_disabled"
    # A wrong password does not reveal that the account is disabled.
    assert (await login(client, alice.email, "pas le bon mot")).json()["code"] == (
        "bad_credentials"
    )

    enabled = await client.patch(
        f"/api/v1/users/{alice.user_id}", headers=admin.headers, json={"disabled": False}
    )
    assert enabled.json()["disabled"] is False
    signed_in = await login(client, alice.email, PASSWORD)
    assert signed_in.status_code == 200
    assert (
        await client.get("/api/v1/workspaces", headers=cookie(signed_in.cookies[COOKIE]))
    ).status_code == 200


async def test_temporary_password(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    own = await client.post(f"/api/v1/users/{admin.user_id}/password", headers=admin.headers)
    assert own.status_code == 400

    reset = await client.post(f"/api/v1/users/{alice.user_id}/password", headers=admin.headers)
    assert reset.status_code == 200, reset.text
    password = reset.json()["password"]
    assert len(password) >= 16
    assert (await client.get("/api/v1/workspaces", headers=alice.headers)).status_code == 401
    assert (await login(client, alice.email, PASSWORD)).status_code == 401
    assert (await login(client, alice.email, password)).status_code == 200


async def test_deleting_an_account(
    client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    alice = await make_account()
    own = await client.delete(f"/api/v1/users/{admin.user_id}", headers=admin.headers)
    assert own.status_code == 400

    # A workspace alice alone owns, one she shares the ownership of with the admin.
    alone = (
        await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Seule"})
    ).json()
    together = (
        await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Ensemble"})
    ).json()
    added = await client.post(
        f"/api/v1/workspaces/{together['id']}/members",
        headers=admin.headers,
        json={"email": alice.email, "role": "owner"},
    )
    assert added.status_code == 201, added.text

    preview = await client.get(f"/api/v1/users/{alice.user_id}/deletion", headers=admin.headers)
    assert preview.status_code == 200
    assert preview.json() == {
        "personal_workspace": {"id": alice.workspace_id, "name": "Testeur's workspace"},
        "handed_over": [{"id": alone["id"], "name": "Seule"}],
        "left": [{"id": together["id"], "name": "Ensemble"}],
    }

    deleted = await client.delete(f"/api/v1/users/{alice.user_id}", headers=admin.headers)
    assert deleted.status_code == 204, deleted.text
    assert (await client.get("/api/v1/workspaces", headers=alice.headers)).status_code == 401
    assert (await login(client, alice.email, PASSWORD)).status_code == 401
    users = (await client.get("/api/v1/users", headers=admin.headers)).json()
    assert alice.user_id not in {u["id"] for u in users}
    gone = await client.delete(f"/api/v1/users/{alice.user_id}", headers=admin.headers)
    assert gone.status_code == 404

    # Nothing is lost: the admin owns her workspaces, her personal one is now shared.
    mine = {
        w["id"]: w for w in (await client.get("/api/v1/workspaces", headers=admin.headers)).json()
    }
    assert mine[alice.workspace_id]["personal"] is False
    assert mine[alice.workspace_id]["role"] == "owner"
    assert mine[alone["id"]]["role"] == "owner"
    members = (
        await client.get(f"/api/v1/workspaces/{together['id']}/members", headers=admin.headers)
    ).json()
    assert [m["user_id"] for m in members] == [admin.user_id]


async def test_temporary_password_must_be_changed_at_sign_in(
    app: object, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    """A temporary password signs in, then only allows choosing a new one (#127)."""
    reset = await client.post(f"/api/v1/users/{alice.user_id}/password", headers=admin.headers)
    temporary = reset.json()["password"]
    signed = await login(client, alice.email, temporary)
    assert signed.status_code == 200
    assert signed.json()["must_change_password"] is True
    token = signed.cookies[COOKIE]
    headers = cookie(token)

    session = await client.get("/api/v1/auth/session", headers=headers)
    assert session.json()["user"]["must_change_password"] is True
    blocked = await client.get("/api/v1/workspaces", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "password_change_required"

    changed = await client.post(
        "/api/v1/me/password",
        headers=headers,
        json={"current_password": temporary, "new_password": "mon nouveau mot de passe"},
    )
    assert changed.status_code == 204, changed.text
    assert (await client.get("/api/v1/workspaces", headers=headers)).status_code == 200
    session = await client.get("/api/v1/auth/session", headers=headers)
    assert session.json()["user"]["must_change_password"] is False
    # The temporary password no longer signs in.
    assert (await login(client, alice.email, temporary)).status_code == 401


async def test_temporary_password_expires(
    app: object, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    from sqlalchemy import text

    reset = await client.post(f"/api/v1/users/{alice.user_id}/password", headers=admin.headers)
    temporary = reset.json()["password"]
    services = app.state.services  # type: ignore[attr-defined]
    async with services.engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE users SET temporary_password_until = now() - interval '1 minute'"
                " WHERE id = :id"
            ),
            {"id": alice.user_id},
        )
    expired = await login(client, alice.email, temporary)
    assert expired.status_code == 403
    assert expired.json()["code"] == "temporary_password_expired"
    # A wrong password still says nothing more.
    assert (await login(client, alice.email, "pas le bon mot de passe")).status_code == 401
