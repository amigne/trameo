"""Personal access tokens (#212, ADR 0037)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from tests.conftest import Account, MakeAccount
from trameo.access.scope import cap_role
from trameo.api.security import token_limiter
from trameo.core.token_scope import TokenScope, set_token_scope
from trameo.identity.credentials import token_hash
from trameo.identity.service import SessionEnded

pytestmark = pytest.mark.db


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create(client: httpx.AsyncClient, owner: Account, **body: Any) -> dict[str, Any]:
    body = {"name": "Script", "access": "write", **body}
    response = await client.post("/api/v1/me/tokens", headers=owner.headers, json=body)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _shared(client: httpx.AsyncClient, owner: Account, name: str) -> str:
    response = await client.post("/api/v1/workspaces", headers=owner.headers, json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _sql(app: FastAPI, statement: str, **values: object) -> None:
    async with app.state.services.engine.begin() as conn:
        await conn.execute(text(statement), values)


async def test_create_use_list_and_revoke(client: httpx.AsyncClient, alice: Account) -> None:
    created = await _create(client, alice, name="  Backup   script ")
    secret = created["token"]
    assert secret.startswith("trm_")
    assert len(secret) == 4 + 43
    assert created["name"] == "Backup script"
    assert created["last_chars"] == secret[-4:]
    assert created["workspace_ids"] is None
    assert created["last_used_at"] is None

    spaces = await client.get("/api/v1/workspaces", headers=_bearer(secret))
    assert spaces.status_code == 200, spaces.text
    assert [w["id"] for w in spaces.json()] == [alice.workspace_id]

    listed = (await client.get("/api/v1/me/tokens", headers=alice.headers)).json()
    assert [t["id"] for t in listed] == [created["id"]]
    assert "token" not in listed[0]
    assert listed[0]["last_used_at"] is not None

    revoked = await client.delete(f"/api/v1/me/tokens/{created['id']}", headers=alice.headers)
    assert revoked.status_code == 204
    refused = await client.get("/api/v1/workspaces", headers=_bearer(secret))
    assert refused.status_code == 401
    assert refused.json()["code"] == "token_invalid"
    assert refused.headers["www-authenticate"] == "Bearer"


async def test_unknown_or_malformed_tokens(client: httpx.AsyncClient) -> None:
    for header in ("Bearer trm_nope", "Bearer ", "Basic abc", "Bearer " + "x" * 300):
        response = await client.get("/api/v1/workspaces", headers={"Authorization": header})
        assert response.status_code == 401, header
        assert response.json()["code"] == "token_invalid"


async def test_one_identity_per_request(client: httpx.AsyncClient, alice: Account) -> None:
    secret = (await _create(client, alice))["token"]
    both = await client.get("/api/v1/workspaces", headers={**alice.headers, **_bearer(secret)})
    assert both.status_code == 400
    assert both.json()["code"] == "ambiguous_credentials"


async def test_what_a_token_never_does(
    client: httpx.AsyncClient, alice: Account, admin: Account
) -> None:
    secret = (await _create(client, alice))["token"]
    calls = [
        ("GET", "/api/v1/me/tokens", None),
        ("POST", "/api/v1/me/tokens", {"name": "x", "access": "read"}),
        ("GET", "/api/v1/me/sessions", None),
        ("POST", "/api/v1/me/password", {"current_password": "a", "new_password": "b" * 12}),
        ("DELETE", "/api/v1/me", {"password": "a"}),
    ]
    for method, path, body in calls:
        response = await client.request(method, path, headers=_bearer(secret), json=body)
        assert response.status_code == 403, (path, response.text)
        assert response.json()["code"] == "session_required"

    admin_secret = (await _create(client, admin))["token"]
    for path in ("/api/v1/users", "/api/v1/admin/tokens"):
        response = await client.get(path, headers=_bearer(admin_secret))
        assert response.status_code == 403, path
        assert response.json()["code"] == "session_required"


async def test_read_only_token(client: httpx.AsyncClient, alice: Account) -> None:
    shared = await _shared(client, alice, "Read-only space")
    secret = (await _create(client, alice, access="read"))["token"]

    spaces = (await client.get("/api/v1/workspaces", headers=_bearer(secret))).json()
    assert {w["id"]: w["role"] for w in spaces} == {
        alice.workspace_id: "viewer",
        shared: "viewer",
    }
    members = await client.get(f"/api/v1/workspaces/{shared}/members", headers=_bearer(secret))
    assert members.status_code == 200, members.text

    for method, path, body in [
        ("POST", "/api/v1/workspaces", {"name": "No"}),
        ("PATCH", f"/api/v1/workspaces/{shared}", {"name": "No"}),
        ("PATCH", "/api/v1/me", {"name": "No"}),
    ]:
        response = await client.request(method, path, headers=_bearer(secret), json=body)
        assert response.status_code == 403, (path, response.text)
        assert response.json()["code"] == "token_read_only"

    # The same account, signed in, is not capped by the token used before.
    renamed = await client.patch(
        f"/api/v1/workspaces/{shared}", headers=alice.headers, json={"name": "Renamed"}
    )
    assert renamed.status_code == 200, renamed.text
    roles = {
        w["id"]: w["role"]
        for w in (await client.get("/api/v1/workspaces", headers=alice.headers)).json()
    }
    assert roles[shared] == "owner"


async def test_token_limited_to_workspaces(client: httpx.AsyncClient, alice: Account) -> None:
    allowed = await _shared(client, alice, "Allowed")
    other = await _shared(client, alice, "Other")
    secret = (await _create(client, alice, workspace_ids=[allowed]))["token"]

    spaces = (await client.get("/api/v1/workspaces", headers=_bearer(secret))).json()
    assert [w["id"] for w in spaces] == [allowed]

    renamed = await client.patch(
        f"/api/v1/workspaces/{allowed}", headers=_bearer(secret), json={"name": "Renamed"}
    )
    assert renamed.status_code == 200, renamed.text
    for path in (
        f"/api/v1/workspaces/{other}/pages",
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
    ):
        hidden = await client.get(path, headers=_bearer(secret))
        assert hidden.status_code == 404, path


async def test_token_creation_checks(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    bad = [
        ({"name": "   ", "access": "write"}, 422, "invalid_token_name"),
        ({"name": "x" * 101, "access": "write"}, 422, "invalid_token_name"),
        ({"name": "x", "access": "write", "workspace_ids": []}, 422, "token_without_workspace"),
        (
            {"name": "x", "access": "write", "workspace_ids": [bob.workspace_id]},
            404,
            "workspace_not_found",
        ),
        (
            {"name": "x", "access": "write", "workspace_ids": [str(uuid4())]},
            404,
            "workspace_not_found",
        ),
        (
            {
                "name": "x",
                "access": "write",
                "expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
            },
            422,
            "invalid_token_expiry",
        ),
    ]
    for body, code, error in bad:
        response = await client.post("/api/v1/me/tokens", headers=alice.headers, json=body)
        assert response.status_code == code, (body, response.text)
        assert response.json().get("code") == error, (body, response.text)
    wrong_access = await client.post(
        "/api/v1/me/tokens", headers=alice.headers, json={"name": "x", "access": "admin"}
    )
    assert wrong_access.status_code == 422


async def test_expired_token_and_disabled_owner(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    carol = await make_account()
    soon = datetime.now(UTC) + timedelta(days=7)
    created = await _create(client, carol, expires_at=soon.isoformat())
    assert datetime.fromisoformat(created["expires_at"]) == soon
    secret = created["token"]
    assert (await client.get("/api/v1/workspaces", headers=_bearer(secret))).status_code == 200

    await _sql(
        app,
        "UPDATE api_tokens SET expires_at = now() - interval '1 minute' WHERE id = :id",
        id=created["id"],
    )
    assert (await client.get("/api/v1/workspaces", headers=_bearer(secret))).status_code == 401
    listed = (await client.get("/api/v1/me/tokens", headers=carol.headers)).json()
    assert listed[0]["expired"] is True

    other = (await _create(client, carol))["token"]
    disabled = await client.patch(
        f"/api/v1/users/{carol.user_id}", headers=admin.headers, json={"disabled": True}
    )
    assert disabled.status_code == 200, disabled.text
    assert (await client.get("/api/v1/workspaces", headers=_bearer(other))).status_code == 401
    # #473: re-enabled, the account does not get its old tokens back.
    enabled = await client.patch(
        f"/api/v1/users/{carol.user_id}", headers=admin.headers, json={"disabled": False}
    )
    assert enabled.status_code == 200, enabled.text
    assert (await client.get("/api/v1/workspaces", headers=_bearer(other))).status_code == 401
    assert (await client.get("/api/v1/me/tokens", headers=carol.headers)).status_code == 401


async def test_bearer_requests_skip_the_origin_check(
    client: httpx.AsyncClient, alice: Account
) -> None:
    secret = (await _create(client, alice))["token"]
    foreign = {"Origin": "https://elsewhere.example"}
    created = await client.post(
        "/api/v1/workspaces", headers={**foreign, **_bearer(secret)}, json={"name": "Remote"}
    )
    assert created.status_code == 201, created.text
    # A cookie still needs the same origin.
    refused = await client.post(
        "/api/v1/workspaces", headers={**foreign, **alice.headers}, json={"name": "Forged"}
    )
    assert refused.status_code == 403
    assert refused.json()["code"] == "origin_refused"


async def test_rate_limit_per_token(client: httpx.AsyncClient, alice: Account) -> None:
    created = await _create(client, alice)
    key = f"token:{created['id']}"
    for _ in range(token_limiter.limit):
        token_limiter.hit(key)
    try:
        response = await client.get("/api/v1/workspaces", headers=_bearer(created["token"]))
        assert response.status_code == 429
        assert response.json()["code"] == "too_many_requests"
        assert int(response.headers["retry-after"]) >= 1
    finally:
        token_limiter.reset(key)


async def test_administrator_sees_and_revokes_every_token(
    client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    created = await _create(client, alice, name="Alice's script")
    listed = (await client.get("/api/v1/admin/tokens", headers=admin.headers)).json()
    mine = next(t for t in listed if t["id"] == created["id"])
    assert mine["owner_id"] == alice.user_id
    assert mine["owner_email"] == alice.email
    assert "token" not in mine

    forbidden = await client.get("/api/v1/admin/tokens", headers=alice.headers)
    assert forbidden.status_code == 403

    # Alice cannot revoke another account's token from her own list.
    admin_token = await _create(client, admin)
    missing = await client.delete(f"/api/v1/me/tokens/{admin_token['id']}", headers=alice.headers)
    assert missing.status_code == 404

    revoked = await client.delete(f"/api/v1/admin/tokens/{created['id']}", headers=admin.headers)
    assert revoked.status_code == 204
    assert (
        await client.get("/api/v1/workspaces", headers=_bearer(created["token"]))
    ).status_code == 401
    again = await client.delete(f"/api/v1/admin/tokens/{created['id']}", headers=admin.headers)
    assert again.status_code == 404


async def test_too_many_tokens(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    dave = await make_account()
    await _sql(
        app,
        "INSERT INTO api_tokens (user_id, name, token_hash, last_chars, access)"
        " SELECT CAST(:user AS uuid), 'bulk ' || n,"
        " sha256(convert_to(:name || n, 'UTF8')), 'abcd', 'read'"
        " FROM generate_series(1, 50) AS n",
        user=dave.user_id,
        name=dave.user_id,
    )
    response = await client.post(
        "/api/v1/me/tokens", headers=dave.headers, json={"name": "one more", "access": "read"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "too_many_tokens"


def test_cap_role() -> None:
    owner, stranger, allowed, other = uuid4(), uuid4(), uuid4(), uuid4()
    try:
        set_token_scope(TokenScope(uuid4(), owner, "read", frozenset({allowed})))
        assert cap_role(owner, allowed, "owner") == "viewer"
        assert cap_role(owner, allowed, "commenter") == "viewer"
        assert cap_role(owner, allowed, "viewer") == "viewer"
        assert cap_role(owner, other, "owner") is None
        assert cap_role(owner, allowed, None) is None
        # Only the token's owner is capped: the roles of other accounts stay as stored.
        assert cap_role(stranger, other, "editor") == "editor"
        set_token_scope(TokenScope(uuid4(), owner, "write", None))
        assert cap_role(owner, other, "owner") == "owner"
        set_token_scope(None)
        assert cap_role(owner, other, "owner") == "owner"
    finally:
        set_token_scope(None)


async def test_sync_decisions_use_the_connections_own_token(
    app: FastAPI, client: httpx.AsyncClient, alice: Account
) -> None:
    """The sync authorizer caps a connection's role with that connection's token, not the
    token of the task that runs the decision (#287): pending subscriptions are decided
    again from the task of another connection, whose context holds another token."""
    other = await _shared(client, alice, "Other")
    secret = (await _create(client, alice, workspace_ids=[alice.workspace_id]))["token"]
    services = app.state.services
    limited = await services.tokens.resolve(secret)
    assert limited is not None
    session = await services.identity.resolve_session(alice.token)
    assert session is not None
    authorizer = services.authorizer
    for running in (None, session.token, TokenScope(uuid4(), uuid4(), "write", None)):
        set_token_scope(running)
        try:
            assert await authorizer(limited, f"space-{other}", "read") == "deny"
            assert await authorizer(limited, f"space-{alice.workspace_id}", "write") == "allow"
            assert await authorizer(session, f"space-{other}", "write") == "allow"
        finally:
            set_token_scope(None)
    # Seen from the limited token's own task, the browser session keeps its full role.
    set_token_scope(limited.token)
    try:
        assert await authorizer(session, f"space-{other}", "write") == "allow"
    finally:
        set_token_scope(None)


async def test_revoking_a_token_closes_its_sync_connections(
    client: httpx.AsyncClient, admin: Account, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#468: by its owner and by an administrator."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    closed: list[Callable[[object], bool]] = []
    monkeypatch.setattr(services.hub, "revoke", lambda predicate: closed.append(predicate) or 0)
    for who, url in ((alice, "/api/v1/me/tokens"), (admin, "/api/v1/admin/tokens")):
        created = await _create(client, alice)
        opened = await services.tokens.resolve(created["token"])
        assert opened is not None
        other = await services.tokens.resolve((await _create(client, alice))["token"])
        assert other is not None
        closed.clear()
        revoked = await client.delete(f"{url}/{created['id']}", headers=who.headers)
        assert revoked.status_code == 204
        [predicate] = closed
        assert predicate(opened)
        assert not predicate(other)


async def test_nothing_is_created_by_a_session_that_has_ended(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The password changes, or the account is disabled, while the request is under way."""
    services = app.state.services
    create = services.tokens.create
    user_id = UUID(alice.user_id)

    async def after_a_change(*args: Any, **kwargs: Any) -> Any:
        assert await services.identity.reset_password(alice.email, "remis par la machine")
        return await create(*args, **kwargs)

    monkeypatch.setattr(services.tokens, "create", after_a_change)
    refused = await client.post(
        "/api/v1/me/tokens", headers=alice.headers, json={"name": "t", "access": "write"}
    )
    assert refused.status_code == 401, refused.text
    assert refused.json()["code"] == "login_required"
    assert await services.tokens.of_user(user_id) == []

    application = await services.oauth.register(
        "App", ["https://app.example/back"], approved=True, ip=None
    )

    async def code(session: bytes) -> str:
        return str(
            await services.oauth.issue_code(
                application,
                user_id,
                redirect_uri="https://app.example/back",
                challenge="c" * 43,
                access="read",
                workspace_ids=None,
                session=session,
            )
        )

    with pytest.raises(SessionEnded):
        await code(token_hash(alice.token))
    again = await services.identity.open_session(user_id, None)
    assert await code(token_hash(again))


async def test_a_limited_token_does_not_choose_where_notifications_go(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """They come from every workspace of the account."""
    limited = (await _create(client, alice, workspace_ids=[alice.workspace_id]))["token"]
    whole = (await _create(client, alice, workspace_ids=None))["token"]
    quiet = {"enabled": True, "start": "22:00", "end": "07:00", "urgent": True}
    channel = {"kind": "webhook", "name": "x", "settings": {"url": "https://a.example/in"}}
    base = "/api/v1/notifications"
    for method, path, body in (
        ("POST", "/channels", channel),
        ("PATCH", f"/channels/{uuid4()}", {"enabled": True}),
        ("PUT", "/preferences", {"cells": []}),
        ("PUT", "/quiet-hours", quiet),
        ("DELETE", f"/channels/{uuid4()}", None),
        ("POST", f"/channels/{uuid4()}/test", {}),
        ("POST", "/read", {}),
    ):
        refused = await client.request(
            method, base + path, headers={"Authorization": f"Bearer {limited}"}, json=body
        )
        assert refused.status_code == 403, (path, refused.text)
        assert refused.json()["code"] == "token_limited"
    # The applications for Windows and Android have a token for the whole account.
    kept = await client.put(
        base + "/quiet-hours", headers={"Authorization": f"Bearer {whole}"}, json=quiet
    )
    assert kept.status_code == 200, kept.text
