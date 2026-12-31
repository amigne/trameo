"""OAuth for MCP connectors (#498): discovery, registration under the administrator's
policy, consent, PKCE, short-lived tokens with rotating refresh tokens, revocation."""

import base64
import hashlib
import secrets
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest

from tests.conftest import Account

pytestmark = pytest.mark.db

REDIRECT = "https://client.example/callback"
INIT = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


@pytest.fixture(autouse=True)
def _fresh_limits() -> None:
    from trameo.api import oauth
    from trameo.api.v1 import oauth as consent

    for limiter in (
        oauth.register_limiter,
        oauth.register_network_limiter,
        oauth.register_all_limiter,
        oauth.token_limiter,
        consent.consent_limiter,
    ):
        limiter._hits.clear()


@pytest.fixture(autouse=True)
def _public_url(client: httpx.AsyncClient) -> Any:
    """OAuth needs a configured public address (#686); a deployment sets TRAMEO_PUBLIC_URL."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    before = services.settings.public_url
    services.settings.public_url = "http://test"
    yield
    services.settings.public_url = before


async def _policy(
    client: httpx.AsyncClient, admin: Account, policy: str, hosts: list[str] | None = None
) -> dict[str, Any]:
    response = await client.put(
        "/api/v1/admin/oauth", headers=admin.headers, json={"policy": policy, "hosts": hosts or []}
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def _register(client: httpx.AsyncClient, redirect: str = REDIRECT) -> httpx.Response:
    return await client.post(
        "/api/oauth/register",
        json={
            "client_name": "Assistant\u0007 Example",
            "redirect_uris": [redirect],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
    )


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _request(client_id: str, challenge: str, redirect: str = REDIRECT) -> dict[str, str]:
    return {
        "client_id": client_id,
        "redirect_uri": redirect,
        "response_type": "code",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "scope": "read write",
        "resource": "http://test/api/mcp",
    }


async def _consent(
    client: httpx.AsyncClient, user: Account, client_id: str, **answer: Any
) -> tuple[str, dict[str, list[str]]]:
    verifier, challenge = _pkce()
    response = await client.post(
        "/api/v1/oauth/authorization",
        headers=user.headers,
        json={**_request(client_id, challenge), "state": "xyz", "allow": True, **answer},
    )
    assert response.status_code == 200, response.text
    target = urlsplit(response.json()["redirect_to"])
    assert f"{target.scheme}://{target.netloc}{target.path}" == REDIRECT
    return verifier, parse_qs(target.query)


async def _token(client: httpx.AsyncClient, **form: str) -> httpx.Response:
    return await client.post("/api/oauth/token", data=form)


async def _mcp(client: httpx.AsyncClient, token: str) -> httpx.Response:
    return await client.post(
        "/api/mcp",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        json=INIT,
    )


async def test_off_by_default(client: httpx.AsyncClient) -> None:
    assert (await client.get("/.well-known/oauth-authorization-server")).status_code == 404
    assert (await client.get("/.well-known/oauth-protected-resource/api/mcp")).status_code == 404
    assert (await _register(client)).status_code == 403
    refused = await client.post("/api/mcp", json=INIT)
    assert refused.status_code == 401
    assert "resource_metadata" not in refused.headers["www-authenticate"]


async def test_public_url_required(client: httpx.AsyncClient, admin: Account) -> None:
    """With OAuth on but TRAMEO_PUBLIC_URL unset, OAuth is not served (#686): the metadata
    is absent and registration is refused, rather than built from the request's host."""
    await _policy(client, admin, "open")
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    services.settings.public_url = None

    assert (await client.get("/.well-known/oauth-authorization-server")).status_code == 404
    assert (await client.get("/.well-known/oauth-protected-resource/api/mcp")).status_code == 404

    refused = await _register(client)
    assert refused.status_code == 503, refused.text
    assert refused.json()["error"] == "server_error"

    # The 401 of the MCP server no longer points at metadata that cannot be served.
    unauthorized = await client.post("/api/mcp", json=INIT)
    assert unauthorized.status_code == 401
    assert "resource_metadata" not in unauthorized.headers["www-authenticate"]

    # The administration says why (#815).
    view = (await client.get("/api/v1/admin/oauth", headers=admin.headers)).json()
    assert view["public_url_set"] is False
    services.settings.public_url = "http://test"
    view = (await client.get("/api/v1/admin/oauth", headers=admin.headers)).json()
    assert view["public_url_set"] is True


async def test_the_whole_flow(client: httpx.AsyncClient, admin: Account, alice: Account) -> None:
    await _policy(client, admin, "open")
    refused = await client.post("/api/mcp", json=INIT)
    assert refused.status_code == 401
    challenge_header = refused.headers["www-authenticate"]
    assert 'resource_metadata="http://test/.well-known/oauth-protected-resource/api/mcp"' in (
        challenge_header
    )
    resource = (await client.get("/.well-known/oauth-protected-resource/api/mcp")).json()
    assert resource["resource"] == "http://test/api/mcp"
    [issuer] = resource["authorization_servers"]
    server = (await client.get("/.well-known/oauth-authorization-server")).json()
    assert server["issuer"] == issuer
    assert server["code_challenge_methods_supported"] == ["S256"]

    registered = await _register(client)
    assert registered.status_code == 201, registered.text
    client_id = registered.json()["client_id"]
    assert registered.json()["client_name"] == "Assistant Example"

    shown = await client.get(
        "/api/v1/oauth/authorization",
        headers=alice.headers,
        params=_request(client_id, _pkce()[1]),
    )
    assert shown.status_code == 200, shown.text
    assert shown.json() == {
        "client_name": "Assistant Example",
        "redirect_host": "client.example",
        "access": "write",
    }

    verifier, query = await _consent(
        client, alice, client_id, access="write", workspace_ids=[alice.workspace_id]
    )
    assert query["state"] == ["xyz"]
    assert query["iss"] == [issuer]
    [code] = query["code"]

    wrong = await _token(
        client,
        grant_type="authorization_code",
        code=code,
        client_id=client_id,
        redirect_uri=REDIRECT,
        code_verifier=_pkce()[0],
    )
    assert wrong.status_code == 400
    assert wrong.json()["error"] == "invalid_grant"
    # A wrong verifier uses the code up.
    verifier, query = await _consent(client, alice, client_id, access="write")
    [code] = query["code"]
    granted = await _token(
        client,
        grant_type="authorization_code",
        code=code,
        client_id=client_id,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
        resource="http://test/api/mcp",
    )
    assert granted.status_code == 200, granted.text
    tokens = granted.json()
    assert tokens["token_type"] == "Bearer"  # noqa: S105
    assert tokens["expires_in"] == 3600
    assert tokens["scope"] == "write"
    assert granted.headers["cache-control"] == "no-store"
    again = await _token(
        client,
        grant_type="authorization_code",
        code=code,
        client_id=client_id,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
    )
    assert again.json()["error"] == "invalid_grant"

    listed = await _mcp(client, tokens["access_token"])
    assert listed.status_code == 200, listed.text
    assert "create_page" in {t["name"] for t in listed.json()["result"]["tools"]}
    # The token reaches Trameo through the MCP server only (#696).
    bearer = {"Authorization": f"Bearer {tokens['access_token']}"}
    direct = await client.get("/api/v1/workspaces", headers=bearer)
    assert direct.status_code == 403
    assert direct.json()["code"] == "token_for_mcp"
    called = await client.post(
        "/api/mcp",
        headers={**bearer, "Accept": "application/json"},
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "list_workspaces", "arguments": {}},
        },
    )
    assert called.status_code == 200, called.text
    assert not called.json()["result"].get("isError"), called.text
    assert alice.workspace_id in called.json()["result"]["content"][0]["text"]
    mine = (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
    [app] = [t for t in mine if t["application"]]
    assert app["name"] == "Assistant Example"
    assert app["access"] == "write"
    assert app["workspace_ids"] is None
    assert app["expired"] is False

    renewed = await _token(
        client,
        grant_type="refresh_token",
        refresh_token=tokens["refresh_token"],
        client_id=client_id,
    )
    assert renewed.status_code == 200, renewed.text
    fresh = renewed.json()
    assert fresh["refresh_token"] != tokens["refresh_token"]
    assert (await _mcp(client, tokens["access_token"])).status_code == 401
    assert (await _mcp(client, fresh["access_token"])).status_code == 200
    # The old refresh token again: stolen, the grant is revoked.
    reused = await _token(
        client,
        grant_type="refresh_token",
        refresh_token=tokens["refresh_token"],
        client_id=client_id,
    )
    assert reused.json()["error"] == "invalid_grant"
    assert (await _mcp(client, fresh["access_token"])).status_code == 401
    mine = (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
    assert [t for t in mine if t["application"]] == []


async def _grant(client: httpx.AsyncClient, user: Account, client_id: str, **answer: Any) -> Any:
    verifier, query = await _consent(client, user, client_id, **answer)
    [code] = query["code"]
    response = await _token(
        client,
        grant_type="authorization_code",
        code=code,
        client_id=client_id,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_new_consent_replaces_the_previous_grant(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    """A second consent of the same application replaces the first grant (#675)."""
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    first = await _grant(
        client, alice, client_id, access="read", workspace_ids=[alice.workspace_id]
    )
    second = await _grant(
        client, alice, client_id, access="read", workspace_ids=[alice.workspace_id]
    )

    mine = (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
    assert len([t for t in mine if t["application"]]) == 1
    # The first grant is gone: its access token no longer works, the second one does.
    assert (await _mcp(client, first["access_token"])).status_code == 401
    assert (await _mcp(client, second["access_token"])).status_code == 200


async def test_a_failed_consent_keeps_the_previous_grant(
    client: httpx.AsyncClient, admin: Account, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new grant and the end of the former one are one transaction (#909)."""
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    first = await _grant(
        client, alice, client_id, access="read", workspace_ids=[alice.workspace_id]
    )
    with monkeypatch.context() as patch:
        # The limit is reached once the former grant no longer counts.
        patch.setattr("trameo.identity.tokens.MAX_TOKENS", 0)
        with pytest.raises(AssertionError):
            await _grant(
                client, alice, client_id, access="read", workspace_ids=[alice.workspace_id]
            )
    assert (await _mcp(client, first["access_token"])).status_code == 200


async def test_expired_grants_do_not_count(
    client: httpx.AsyncClient, admin: Account, alice: Account, database_url: str
) -> None:
    """A grant whose refresh token has expired is removed and no longer counts toward the
    account's token limit (#675)."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    await _grant(client, alice, client_id, access="read", workspace_ids=[alice.workspace_id])

    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE api_tokens SET refresh_expires_at = now() - interval '1 day' "
                    "WHERE oauth_client_id IS NOT NULL"
                )
            )
    finally:
        await engine.dispose()

    # Any token creation for the account purges the dead grant beforehand.
    created = await client.post(
        "/api/v1/me/tokens", headers=alice.headers, json={"name": "Personal", "access": "read"}
    )
    assert created.status_code == 201, created.text
    mine = (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
    assert [t for t in mine if t["application"]] == []


async def test_registration_rate_limited_overall(
    client: httpx.AsyncClient, admin: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Registrations are capped per instance, not only per address (#674)."""
    from trameo.api import oauth

    await _policy(client, admin, "open")
    monkeypatch.setattr(oauth.register_all_limiter, "limit", 2)
    assert (await _register(client)).status_code == 201
    assert (await _register(client)).status_code == 201
    refused = await _register(client)
    assert refused.status_code == 429
    assert refused.json()["error"] == "slow_down"


async def test_registration_evicts_an_unused_client(
    client: httpx.AsyncClient, admin: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At the cap, the oldest unused registration is forgotten so a new one still fits,
    keeping room for applications in use (#674)."""
    from trameo.identity import oauth as idoauth

    await _policy(client, admin, "open")

    async def clients() -> list[dict[str, Any]]:
        view = (await client.get("/api/v1/admin/oauth", headers=admin.headers)).json()
        return list(view["clients"])

    # An unused registration to evict, then the cap set exactly at the current count.
    stale = await _register(client)
    assert stale.status_code == 201
    at_cap = len(await clients())
    monkeypatch.setattr(idoauth, "MAX_CLIENTS", at_cap)

    extra = await _register(client)
    assert extra.status_code == 201, extra.text
    after = await clients()
    # The count did not grow: an unused registration was evicted to make room.
    assert len(after) == at_cap
    assert extra.json()["client_id"] in [c["id"] for c in after]


async def test_closing_oauth_refuses_tokens_and_removes_grants(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    """Turning OAuth off removes the grants of applications and refuses their tokens at
    once, instead of leaving them live until they expire (#687)."""
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    token = (
        await _grant(client, alice, client_id, access="read", workspace_ids=[alice.workspace_id])
    )["access_token"]
    assert (await _mcp(client, token)).status_code == 200

    await _policy(client, admin, "off")
    assert (await _mcp(client, token)).status_code == 401
    mine = (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
    assert [t for t in mine if t["application"]] == []


async def test_a_disallowed_connector_token_is_refused_before_it_expires(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    """Even when its grant has not been swept, a token of an application no longer allowed
    is refused at request time (#687)."""
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    token = (
        await _grant(client, alice, client_id, access="read", workspace_ids=[alice.workspace_id])
    )["access_token"]

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    await services.instance.set_oauth("off", (), UUID(admin.user_id))

    assert (await _mcp(client, token)).status_code == 401
    # The grant itself was not removed (the admin endpoint was bypassed), yet the token is
    # refused, so an access token does not outlive the application being closed.
    mine = (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
    assert any(t["application"] for t in mine)


async def test_refusal_and_revocation(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    _, query = await _consent(client, alice, client_id, allow=False)
    assert query["error"] == ["access_denied"]
    assert "code" not in query

    # Errors never go to an address that was not registered.
    elsewhere = await client.get(
        "/api/v1/oauth/authorization",
        headers=alice.headers,
        params=_request(client_id, _pkce()[1], "https://evil.example/cb"),
    )
    assert elsewhere.status_code == 400
    assert elsewhere.json()["code"] == "oauth_bad_redirect"
    plain = await client.get(
        "/api/v1/oauth/authorization",
        headers=alice.headers,
        params={**_request(client_id, _pkce()[1]), "code_challenge_method": "plain"},
    )
    assert plain.json()["code"] == "oauth_invalid_request"

    verifier, query = await _consent(client, alice, client_id, access="read")
    tokens = (
        await _token(
            client,
            grant_type="authorization_code",
            code=query["code"][0],
            client_id=client_id,
            redirect_uri=REDIRECT,
            code_verifier=verifier,
        )
    ).json()
    listed = await _mcp(client, tokens["access_token"])
    assert "create_page" not in {t["name"] for t in listed.json()["result"]["tools"]}
    [app] = [
        t
        for t in (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
        if t["application"]
    ]
    revoked = await client.delete(f"/api/v1/me/tokens/{app['id']}", headers=alice.headers)
    assert revoked.status_code == 204
    assert (await _mcp(client, tokens["access_token"])).status_code == 401
    gone = await _token(
        client,
        grant_type="refresh_token",
        refresh_token=tokens["refresh_token"],
        client_id=client_id,
    )
    assert gone.json()["error"] == "invalid_grant"

    # RFC 7009: the client revokes its own grant.
    verifier, query = await _consent(client, alice, client_id)
    tokens = (
        await _token(
            client,
            grant_type="authorization_code",
            code=query["code"][0],
            client_id=client_id,
            redirect_uri=REDIRECT,
            code_verifier=verifier,
        )
    ).json()
    done = await client.post(
        "/api/oauth/revoke", data={"token": tokens["refresh_token"], "client_id": client_id}
    )
    assert done.status_code == 200
    assert (await _mcp(client, tokens["access_token"])).status_code == 401


@pytest.mark.parametrize(
    "redirect",
    [
        "http://client.example/callback",  # plain http outside the loopback interface
        "https://client.example/callback#x",
        "javascript:alert(1)",
        "ftp://client.example/",
        # Read differently by browsers and by Python (#669).
        "https://evil.example\\@client.example/callback",
        "https://evil.example%5C@client.example/callback",
        "https://user@client.example/callback",
        "https://client%2Eexample/callback",
        "https://client.example /callback",
        "https://clïent.example/callback",
        "https://client.example\t/callback",
        "https:client.example/callback",
        "https://[fe80::1]/callback",
        "https://client.example:0/callback",
    ],
)
async def test_redirect_addresses_refused(
    client: httpx.AsyncClient, admin: Account, redirect: str
) -> None:
    await _policy(client, admin, "open")
    refused = await _register(client, redirect)
    assert refused.status_code == 400
    assert refused.json()["error"] == "invalid_redirect_uri"


async def test_loopback_any_port(client: httpx.AsyncClient, admin: Account, alice: Account) -> None:
    await _policy(client, admin, "open")
    registered = await _register(client, "http://127.0.0.1:33418/callback")
    assert registered.status_code == 201, registered.text
    shown = await client.get(
        "/api/v1/oauth/authorization",
        headers=alice.headers,
        params=_request(
            registered.json()["client_id"], _pkce()[1], "http://127.0.0.1:50000/callback"
        ),
    )
    assert shown.status_code == 200, shown.text


async def test_allowlist(client: httpx.AsyncClient, admin: Account, alice: Account) -> None:
    await _policy(client, admin, "allowlist", ["*.example.org", "client.example"])
    assert (await _register(client, "https://other.example/cb")).status_code == 400
    assert (await _register(client, "https://app.example.org/cb")).status_code == 201
    allowed = await _register(client)
    assert allowed.status_code == 201
    client_id = allowed.json()["client_id"]
    # The list changes: the application is no longer allowed.
    await _policy(client, admin, "allowlist", ["*.example.org"])
    shown = await client.get(
        "/api/v1/oauth/authorization",
        headers=alice.headers,
        params=_request(client_id, _pkce()[1]),
    )
    assert shown.status_code == 403
    assert shown.json()["code"] == "oauth_client_not_allowed"
    bad = await client.put(
        "/api/v1/admin/oauth", headers=admin.headers, json={"policy": "open", "hosts": ["a b"]}
    )
    assert bad.status_code == 422


async def test_approval(client: httpx.AsyncClient, admin: Account, alice: Account) -> None:
    await _policy(client, admin, "approval")
    client_id = (await _register(client)).json()["client_id"]
    params = _request(client_id, _pkce()[1])
    pending = await client.get("/api/v1/oauth/authorization", headers=alice.headers, params=params)
    assert pending.status_code == 403
    assert pending.json()["code"] == "oauth_client_pending"
    # Only an administrator sees and approves applications.
    assert (await client.get("/api/v1/admin/oauth", headers=alice.headers)).status_code == 403
    view = (await client.get("/api/v1/admin/oauth", headers=admin.headers)).json()
    [listed] = [c for c in view["clients"] if c["id"] == client_id]
    assert listed["approved"] is False
    assert listed["hosts"] == ["client.example"]
    approved = await client.post(
        f"/api/v1/admin/oauth/clients/{client_id}/approve", headers=admin.headers
    )
    assert approved.status_code == 200
    shown = await client.get("/api/v1/oauth/authorization", headers=alice.headers, params=params)
    assert shown.status_code == 200, shown.text

    verifier, query = await _consent(client, alice, client_id)
    tokens = (
        await _token(
            client,
            grant_type="authorization_code",
            code=query["code"][0],
            client_id=client_id,
            redirect_uri=REDIRECT,
            code_verifier=verifier,
        )
    ).json()
    assert (await _mcp(client, tokens["access_token"])).status_code == 200
    # Deleting the application revokes what it was given.
    deleted = await client.delete(f"/api/v1/admin/oauth/clients/{client_id}", headers=admin.headers)
    assert deleted.status_code == 200
    assert (await _mcp(client, tokens["access_token"])).status_code == 401
    # OAuth off: nothing is renewed any more.
    await _policy(client, admin, "off")
    assert (await _register(client)).status_code == 403


async def test_a_token_never_authorises(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    pat = await client.post(
        "/api/v1/me/tokens", headers=alice.headers, json={"name": "x", "access": "write"}
    )
    bearer = {"Authorization": f"Bearer {pat.json()['token']}"}
    refused = await client.get(
        "/api/v1/oauth/authorization", headers=bearer, params=_request(client_id, _pkce()[1])
    )
    assert refused.status_code in (401, 403)


def test_redirect_host_of_private_schemes() -> None:
    """A private-use scheme is shown and allow-listed as itself, whatever follows (#669)."""
    from trameo.identity.oauth import check_redirect_uri, redirect_host

    assert redirect_host(check_redirect_uri("com.evil.app://client.example/cb")) == "com.evil.app:"
    assert redirect_host(check_redirect_uri("com.example.app:/oauth")) == "com.example.app:"
    assert redirect_host(check_redirect_uri("https://Client.Example:8443/cb")) == "client.example"
    assert redirect_host(check_redirect_uri("http://[::1]:5000/cb")) == "::1"


def test_loopback_redirect_given_is_checked() -> None:
    """Any port on the loopback interface, but the address given is read like a browser
    reads it (#695)."""
    from trameo.identity.oauth import redirect_matches

    registered = ("http://127.0.0.1/cb", "http://localhost:4000/cb")
    assert redirect_matches(registered, "http://127.0.0.1:5000/cb")
    assert redirect_matches(registered, "http://localhost/cb")
    for given in (
        "http://evil.example\\@127.0.0.1/cb",
        "http://evil.example%5C@127.0.0.1/cb",
        "http://evil.example@127.0.0.1/cb",
        "http://evil.example\\@localhost/cb",
        "http://127.0.0.1:5000/cb#x",
        "http://127.0.0.1:0/cb",
        "http://127.0.0.1/other",
    ):
        assert not redirect_matches(registered, given), given


def test_redirect_matches_rechecks_registered_addresses() -> None:
    """An address registered before a stricter check is no longer matched once it would
    fail the current check (#707)."""
    from trameo.identity.oauth import redirect_matches

    # Non-loopback http is no longer a valid redirect address: a stored one is dropped.
    assert not redirect_matches(("http://client.example/cb",), "http://client.example/cb")
    # A still-valid address keeps matching.
    assert redirect_matches(("https://client.example/cb",), "https://client.example/cb")
    # A stale entry alongside a valid one does not taint the valid match.
    mixed = ("http://client.example/cb", "https://client.example/cb")
    assert redirect_matches(mixed, "https://client.example/cb")
    assert not redirect_matches(mixed, "http://client.example/cb")


def test_private_schemes_are_not_hosts() -> None:
    """A private-use scheme shaped like a host is never allowed by that host (#724)."""
    from trameo.identity.oauth import check_redirect_uri, host_allowed, redirect_host

    allowed = ("claude.ai", "*.anthropic.com", "com.example.app:")
    for uri in ("claude.ai:/cb", "x.anthropic.com:/cb", "claude.ai://claude.ai/cb"):
        assert not host_allowed(redirect_host(check_redirect_uri(uri)), allowed), uri
    assert host_allowed(redirect_host(check_redirect_uri("com.example.app:/cb")), allowed)
    assert host_allowed(redirect_host(check_redirect_uri("https://claude.ai/cb")), allowed)
    assert host_allowed(redirect_host(check_redirect_uri("https://x.anthropic.com/cb")), allowed)


async def test_any_used_refresh_token_revokes_the_grant(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    """Not only the last one replaced: an older one shows a stolen token as well."""
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    for used in range(3):
        grant = await _grant(client, alice, client_id, access="read", workspace_ids=None)
        chain = [grant]
        for _ in range(3):
            renewed = await _token(
                client,
                grant_type="refresh_token",
                refresh_token=chain[-1]["refresh_token"],
                client_id=client_id,
            )
            assert renewed.status_code == 200, renewed.text
            chain.append(renewed.json())
        assert (await _mcp(client, chain[-1]["access_token"])).status_code == 200
        reused = await _token(
            client,
            grant_type="refresh_token",
            refresh_token=chain[used]["refresh_token"],
            client_id=client_id,
        )
        assert reused.json()["error"] == "invalid_grant"
        assert (await _mcp(client, chain[-1]["access_token"])).status_code == 401


async def test_a_new_password_ends_the_pending_codes(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    verifier, query = await _consent(client, alice, client_id)
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    await services.identity.revoke_tokens(UUID(alice.user_id))
    late = await _token(
        client,
        grant_type="authorization_code",
        code=query["code"][0],
        client_id=client_id,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
    )
    assert late.json()["error"] == "invalid_grant"


async def test_a_new_password_during_the_exchange_leaves_no_token(
    client: httpx.AsyncClient, admin: Account, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _policy(client, admin, "open")
    client_id = (await _register(client)).json()["client_id"]
    verifier, query = await _consent(client, alice, client_id)
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    create = services.oauth._tokens.create

    async def meanwhile(*args: Any, **kwargs: Any) -> Any:
        # The code was read; the password changes before the token is made.
        await services.identity.revoke_tokens(UUID(alice.user_id))
        return await create(*args, **kwargs)

    monkeypatch.setattr(services.oauth._tokens, "create", meanwhile)
    late = await _token(
        client,
        grant_type="authorization_code",
        code=query["code"][0],
        client_id=client_id,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
    )
    assert late.json()["error"] == "invalid_grant"
    assert not await services.tokens.of_user(UUID(alice.user_id))


@pytest.mark.parametrize(
    "raw",
    [
        b'{"redirect_uris":["https://a.example/cb"],"grant_types":[{}]}',
        b'{"redirect_uris":["https://a.example/cb"],"response_types":[["code"]]}',
        b'{"redirect_uris":["https://a.example/cb"],"client_name":"\\ud800"}',
        b'{"redirect_uris":[{}]}',
        b'{"redirect_uris":' + b"[" * 15_000,
    ],
)
async def test_an_invalid_registration_is_refused(
    client: httpx.AsyncClient, admin: Account, raw: bytes
) -> None:
    await _policy(client, admin, "open")
    response = await client.post(
        "/api/oauth/register", content=raw, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 400, response.text
    assert response.json()["error"].startswith("invalid_")
