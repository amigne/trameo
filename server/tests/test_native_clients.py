"""Native clients (#91, ADR 0041): device sign-in, sync tickets."""

import asyncio

import httpx
import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from tests.conftest import PASSWORD, Account
from tests.yclient import YClient, eventually
from trameo.api.security import ticket_without_cookie
from trameo.api.sync_tickets import SyncTickets
from trameo.identity.service import IdentityService

pytestmark = pytest.mark.db

DEVICE = "Trameo for Windows (LAPTOP-ANA)"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _sign_in(client: httpx.AsyncClient, account: Account) -> str:
    response = await client.post(
        "/api/v1/auth/device",
        json={"email": account.email, "password": PASSWORD, "device": f"  {DEVICE} "},
    )
    assert response.status_code == 201, response.text
    assert response.json()["user"]["id"] == account.user_id
    token = str(response.json()["token"])
    assert token.startswith("trm_")
    assert "set-cookie" not in response.headers
    return token


async def test_device_sign_in_and_out(client: httpx.AsyncClient, alice: Account) -> None:
    token = await _sign_in(client, alice)
    session = await client.get("/api/v1/auth/session", headers=_bearer(token))
    assert session.json()["user"]["id"] == alice.user_id

    [listed] = (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
    assert listed["name"] == DEVICE
    assert listed["access"] == "write"
    assert listed["workspace_ids"] is None
    assert listed["expires_at"] is None

    wrong = await client.post(
        "/api/v1/auth/device",
        json={"email": alice.email, "password": "pas le bon", "device": DEVICE},
    )
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "bad_credentials"

    # Signing out takes a token: a browser session signs out with /auth/logout.
    cookie = await client.delete("/api/v1/auth/device", headers=alice.headers)
    assert cookie.status_code == 400
    assert cookie.json()["code"] == "token_required"

    out = await client.delete("/api/v1/auth/device", headers=_bearer(token))
    assert out.status_code == 204
    refused = await client.get("/api/v1/auth/session", headers=_bearer(token))
    assert refused.status_code == 401
    assert (await client.get("/api/v1/me/tokens", headers=alice.headers)).json() == []


async def test_sync_tickets_need_a_token(client: httpx.AsyncClient, alice: Account) -> None:
    refused = await client.post("/api/v1/sync/ticket", headers=alice.headers)
    assert refused.status_code == 400
    assert refused.json()["code"] == "token_required"
    anonymous = await client.post("/api/v1/sync/ticket")
    assert anonymous.status_code == 401

    token = await _sign_in(client, alice)
    # Exempt from the origin check, like every request carrying a token alone.
    issued = await client.post(
        "/api/v1/sync/ticket",
        headers={**_bearer(token), "Origin": "http://trameo.localhost"},
    )
    assert issued.status_code == 200, issued.text
    assert issued.json()["ticket"].startswith("trs_")


def test_tickets_are_used_once() -> None:
    tickets = SyncTickets()
    ticket = tickets.issue(b"digest")
    assert tickets.consume("trm_" + ticket[4:]) is None
    assert tickets.consume(ticket) == b"digest"
    assert tickets.consume(ticket) is None


def test_origin_exemption_needs_a_ticket_and_no_cookie() -> None:
    def scope(query: bytes) -> dict[str, object]:
        return {"type": "websocket", "query_string": query}

    assert ticket_without_cookie(scope(b"generation=1&ticket=trs_x"), {})  # type: ignore[arg-type]
    assert not ticket_without_cookie(scope(b"generation=1"), {})  # type: ignore[arg-type]
    assert not ticket_without_cookie(scope(b"xticket=trs_x"), {})  # type: ignore[arg-type]
    assert not ticket_without_cookie(
        scope(b"ticket=trs_x"),  # type: ignore[arg-type]
        {"cookie": "trameo_session=abc"},
    )


async def test_sync_with_a_ticket(server_url: str, alice: Account) -> None:
    base = server_url.replace("ws://", "http://").split("/sync")[0]
    async with httpx.AsyncClient(base_url=base) as http:
        token = await _sign_in(http, alice)

        async def ticket() -> str:
            response = await http.post("/api/v1/sync/ticket", headers=_bearer(token))
            assert response.status_code == 200, response.text
            return str(response.json()["ticket"])

        # The page of a native client is served by the application, not by the server.
        origin = {"Origin": "http://trameo.localhost"}
        first = await ticket()
        url = f"{server_url}&ticket={first}"
        async with YClient(url, alice.root_doc_id, headers=origin) as root:
            assert root.synced.is_set()

            # A ticket opens one connection only.
            async with connect(url, additional_headers=origin) as again:
                with pytest.raises(ConnectionClosed) as info:
                    await again.recv()
                assert info.value.rcvd is not None
                assert info.value.rcvd.code == 4401

            # Signing the device out closes its connections.
            out = await http.delete("/api/v1/auth/device", headers=_bearer(token))
            assert out.status_code == 204
            await eventually(lambda: root.ws is None or root.ws.close_code is not None)

    # Without a ticket, the foreign origin is refused as before.
    with pytest.raises(Exception, match="403"):
        async with connect(server_url, additional_headers=origin):
            pass


async def test_ticket_connections_keep_the_token_limits(server_url: str, alice: Account) -> None:
    base = server_url.replace("ws://", "http://").split("/sync")[0]
    async with httpx.AsyncClient(base_url=base) as http:
        shared = await http.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Club"})
        assert shared.status_code == 201, shared.text
        created = await http.post(
            "/api/v1/me/tokens",
            headers=alice.headers,
            json={"name": "Club only", "access": "write", "workspace_ids": [shared.json()["id"]]},
        )
        assert created.status_code == 201, created.text
        issued = await http.post("/api/v1/sync/ticket", headers=_bearer(created.json()["token"]))
        assert issued.status_code == 200, issued.text
    url = f"{server_url}&ticket={issued.json()['ticket']}"
    # Her personal workspace is outside the token's: it does not exist for the connection.
    async with YClient(url, alice.root_doc_id, wait=False) as root:
        await eventually(lambda: root.denied == ["read"])


async def _script_token(client: httpx.AsyncClient, account: Account) -> str:
    created = await client.post(
        "/api/v1/me/tokens", headers=account.headers, json={"name": "Script", "access": "read"}
    )
    assert created.status_code == 201, created.text
    return str(created.json()["token"])


async def _works(client: httpx.AsyncClient, token: str) -> bool:
    response = await client.get("/api/v1/workspaces", headers=_bearer(token))
    return response.status_code == 200


async def test_a_new_password_revokes_the_tokens(client: httpx.AsyncClient, alice: Account) -> None:
    """Changing one's password revokes every token, those of the devices included (#286):
    a token made with the old password does not outlive it."""
    device, script = await _sign_in(client, alice), await _script_token(client, alice)
    assert await _works(client, device)
    assert await _works(client, script)
    changed = await client.post(
        "/api/v1/me/password",
        headers=alice.headers,
        json={"current_password": PASSWORD, "new_password": "un tout nouveau mot"},
    )
    assert changed.status_code == 204, changed.text
    assert not await _works(client, device)
    assert not await _works(client, script)
    assert (await client.get("/api/v1/me/tokens", headers=alice.headers)).json() == []


async def test_a_password_reset_revokes_the_tokens(
    client: httpx.AsyncClient, alice: Account, admin: Account
) -> None:
    """A temporary password from an administrator revokes the tokens: they do not come
    back once the person chose a new password (#286)."""
    device = await _sign_in(client, alice)
    issued = await client.post(f"/api/v1/users/{alice.user_id}/password", headers=admin.headers)
    assert issued.status_code == 200, issued.text
    temporary = issued.json()["password"]
    signed_in = await client.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": temporary}
    )
    assert signed_in.status_code == 200, signed_in.text
    session = signed_in.cookies.get("trameo_session")
    chosen = await client.post(
        "/api/v1/me/password",
        headers={"Cookie": f"trameo_session={session}"},
        json={"current_password": temporary, "new_password": "mon propre mot de passe"},
    )
    assert chosen.status_code == 204, chosen.text
    assert not await _works(client, device)


async def test_the_command_line_reset_revokes_the_tokens(
    client: httpx.AsyncClient, alice: Account
) -> None:
    device = await _sign_in(client, alice)
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    assert await services.identity.reset_password(alice.email, "remis par la machine")
    assert not await _works(client, device)


@pytest.mark.parametrize("path", ["/api/v1/auth/login", "/api/v1/auth/device"])
@pytest.mark.parametrize("change", ["password", "disabled"])
async def test_a_sign_in_ends_with_the_password_it_used(
    client: httpx.AsyncClient,
    admin: Account,
    alice: Account,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    change: str,
) -> None:
    """Changed, or the account disabled, right after the password was checked: nothing is
    opened, not even for later."""
    identity = client._transport.app.state.services.identity  # type: ignore[attr-defined]
    authenticate = identity.authenticate

    async def then_changed(email: str, password: str) -> object:
        checked = await authenticate(email, password)
        assert checked is not None
        if change == "password":
            assert await identity.reset_password(email, "remis par la machine")
        else:
            assert await identity.set_disabled(checked.user.id, True)
        return checked

    monkeypatch.setattr(identity, "authenticate", then_changed)
    body = {"email": alice.email, "password": PASSWORD, "device": "PC"}
    if path.endswith("login"):
        del body["device"]
    refused = await client.post(path, json=body)
    assert refused.status_code == 401, refused.text
    assert refused.json()["code"] == "bad_credentials"
    assert "set-cookie" not in refused.headers
    account = await identity.find_by_email(alice.email)
    assert await identity.sessions(account.id) == []


async def test_a_new_digest_does_not_bring_an_old_password_back(
    client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    from trameo.identity import service

    identity = client._transport.app.state.services.identity  # type: ignore[attr-defined]
    hashed = service.hash_password

    async def meanwhile(password: str) -> str:
        monkeypatch.setattr(service, "hash_password", hashed)
        assert await identity.reset_password(alice.email, "remis par la machine")
        return await hashed(password)

    monkeypatch.setattr(service, "needs_rehash", lambda digest: True)
    monkeypatch.setattr(service, "hash_password", meanwhile)
    checked = await identity.authenticate(alice.email, PASSWORD)
    monkeypatch.setattr(service, "needs_rehash", lambda digest: False)
    with pytest.raises(service.WrongPassword):
        await identity.open_session(checked.user.id, None, password_hash=checked.password_hash)
    assert await identity.authenticate(alice.email, PASSWORD) is None
    assert await identity.authenticate(alice.email, "remis par la machine") is not None


async def test_a_session_that_ends_while_its_connection_opens(
    server_url: str, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolve = IdentityService.resolve_session

    async def resolved(self: IdentityService, token: str, *, touch: bool = True) -> object:
        # The second look, once the connection is known to whoever closes them.
        return await resolve(self, token) if touch else None

    monkeypatch.setattr(IdentityService, "resolve_session", resolved)
    async with connect(server_url, additional_headers=alice.headers) as socket:
        with pytest.raises(ConnectionClosed) as info:
            async with asyncio.timeout(5):
                await socket.recv()
        assert info.value.rcvd is not None
        assert info.value.rcvd.code == 4401
