"""Accounts, sessions, invitations and rights on workspaces (REST API)."""

import asyncio
import logging
import threading
import time
import uuid
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import PASSWORD, Account, MakeAccount
from trameo.api.security import (
    COOKIE,
    PlainHttpWarningMiddleware,
    RateLimiter,
    attempt,
    same_origin,
)
from trameo.api.v1.auth import account_limiter, account_network_limiter, login_limiter
from trameo.api.v1.invitations import accept_limiter
from trameo.api.v1.workspaces import member_limiter
from trameo.core.config import Settings
from trameo.core.token_scope import reading_for_model
from trameo.identity.credentials import PasswordWork, PasswordWorkBusy, normalize_setup_code

pytestmark = pytest.mark.db


def cookie(token: str) -> dict[str, str]:
    return {"Cookie": f"{COOKIE}={token}"}


# --- Without a database ---------------------------------------------------------


@pytest.mark.parametrize(
    ("origin", "host", "expected"),
    [
        (None, "notes.exemple.fr", True),
        ("https://notes.exemple.fr", "notes.exemple.fr", True),
        ("http://localhost:5173", "localhost:5173", True),
        ("https://pirate.exemple", "notes.exemple.fr", False),
        ("null", "notes.exemple.fr", False),
    ],
)
def test_same_origin(origin: str | None, host: str, expected: bool) -> None:
    assert same_origin(origin, host) is expected


def test_attempt_limit() -> None:
    limiter = RateLimiter(limit=3, window=60)
    for _ in range(3):
        assert not limiter.blocked("ip:1")
        limiter.hit("ip:1")
    assert limiter.blocked("ip:1")
    assert not limiter.blocked("ip:2")
    limiter.reset("ip:1")
    assert not limiter.blocked("ip:1")


def test_setup_code_is_lenient() -> None:
    assert normalize_setup_code("abcd efgh-ijkl mnop") == "ABCD-EFGH-IJKL-MNOP"


# --- First account and sign-in ---------------------------------------------------


async def test_setup_closed_after_the_first_account(
    client: httpx.AsyncClient, admin: Account
) -> None:
    state = (await client.get("/api/v1/auth/session")).json()
    assert state == {"user": None, "setup_required": False}
    response = await client.post(
        "/api/v1/auth/setup",
        json={
            "setup_code": "AAAA-BBBB-CCCC-DDDD",
            "email": "x@exemple.fr",
            "name": "X",
            "password": PASSWORD,
        },
    )
    assert response.status_code == 400
    me = (await client.get("/api/v1/auth/session", headers=admin.headers)).json()
    assert me["user"]["email"] == "admin@exemple.fr"
    assert me["user"]["is_admin"] is True


async def test_sign_in_and_sign_out(client: httpx.AsyncClient, alice: Account) -> None:
    account_limiter.reset(f"email:{alice.email}")
    wrong = await client.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": "mauvais mot"}
    )
    assert wrong.status_code == 401
    unknown = await client.post(
        "/api/v1/auth/login", json={"email": "personne@exemple.fr", "password": PASSWORD}
    )
    assert unknown.status_code == 401
    ok = await client.post(
        "/api/v1/auth/login", json={"email": alice.email.upper(), "password": PASSWORD}
    )
    assert ok.status_code == 200
    token = ok.cookies[COOKIE]
    set_cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    # Outside prod, over plain HTTP: no Secure, so that a local instance works.
    assert "secure" not in set_cookie
    assert (await client.get("/api/v1/workspaces", headers=cookie(token))).status_code == 200

    out = await client.post("/api/v1/auth/logout", headers=cookie(token))
    assert out.headers["clear-site-data"] == '"cache"'
    assert out.status_code == 204
    assert (await client.get("/api/v1/workspaces", headers=cookie(token))).status_code == 401
    # The account's other session stays valid.
    assert (await client.get("/api/v1/workspaces", headers=alice.headers)).status_code == 200


@pytest.mark.parametrize(
    ("env", "secure_cookies", "expected"),
    [
        ("prod", None, True),
        ("prod", False, False),
        ("dev", None, False),
        ("test", True, True),
        ("prod", "", True),
        ("dev", " ", False),
    ],
)
def test_always_secure_cookies(env: str, secure_cookies: bool | str | None, expected: bool) -> None:
    settings = Settings(env=env, secure_cookies=secure_cookies)  # type: ignore[arg-type]
    assert settings.always_secure_cookies is expected


async def test_cookie_secure_over_plain_http_when_required(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A proxy that ends TLS but whose X-Forwarded-Proto does not get through (#146).
    monkeypatch.setattr(app.state.services.settings, "secure_cookies", True)
    ok = await client.post("/api/v1/auth/login", json={"email": alice.email, "password": PASSWORD})
    assert ok.status_code == 200
    assert "secure" in ok.headers["set-cookie"].lower()
    out = await client.post("/api/v1/auth/logout", headers=cookie(ok.cookies[COOKIE]))
    assert "secure" in out.headers["set-cookie"].lower()


async def test_plain_http_warning_once(caplog: pytest.LogCaptureFixture) -> None:
    calls: list[str] = []

    async def inner(scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        calls.append(scope["path"])

    middleware = PlainHttpWarningMiddleware(inner, secure_cookies=True)

    async def request(path: str, scheme: str = "http") -> None:
        scope = {"type": "http", "scheme": scheme, "path": path}
        await middleware(scope, None, None)  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING, logger="trameo.api.security"):
        await request("/healthz")  # health checks of the container: not a client
        await request("/api/v1/me", scheme="https")
        with reading_for_model():
            await request("/api/v1/me")  # the MCP server asks its own API
        assert not caplog.records
        await request("/api/v1/me")
        await request("/api/v1/me")
    assert len(caplog.records) == 1
    assert "TRAMEO_TRUSTED_PROXIES" in caplog.records[0].getMessage()
    assert len(calls) == 5


async def test_too_many_attempts(client: httpx.AsyncClient, alice: Account) -> None:
    """Failures from the client's network stop that network for this account (#469)."""
    key = f"email:{alice.email}|net:127.0.0.0/24"
    account_network_limiter.reset(key)
    try:
        for _ in range(account_network_limiter.limit):
            account_network_limiter.hit(key)
        blocked = await client.post(
            "/api/v1/auth/login", json={"email": alice.email, "password": PASSWORD}
        )
        assert blocked.status_code == 429
    finally:
        account_network_limiter.reset(key)


async def test_failures_elsewhere_slow_the_account_down_without_locking_it(
    app: FastAPI, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#469: 50 failures from 5 networks, then the owner signs in from another one."""
    from trameo.api.v1 import auth

    monkeypatch.setattr(auth, "ACCOUNT_DELAY", 0.05)
    account = f"email:{alice.email}"
    hosts = [f"198.51.{n}.7" for n in range(5)]
    login = {"email": alice.email, "password": "mauvais mot"}
    try:
        for host in hosts:
            transport = httpx.ASGITransport(app=app, client=(host, 4000))
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                for _ in range(login_limiter.limit):
                    assert (await c.post("/api/v1/auth/login", json=login)).status_code == 401
        assert account_limiter.blocked(account)
        owner = httpx.ASGITransport(app=app, client=("203.0.113.20", 4000))
        async with httpx.AsyncClient(transport=owner, base_url="http://test") as c:
            # Still slowed, not refused: a wrong password is still checked (and wrong).
            assert (await c.post("/api/v1/auth/login", json=login)).status_code == 401
            device = await c.post(
                "/api/v1/auth/device",
                json={"email": alice.email, "password": PASSWORD, "device": "Phone"},
            )
            assert device.status_code == 201, device.text
        # The right password gave the account's counter back: signed in at once.
        assert not account_limiter.blocked(account)
        for _ in range(account_limiter.limit):
            account_limiter.hit(account)
        async with httpx.AsyncClient(transport=owner, base_url="http://test") as c:
            ok = await c.post(
                "/api/v1/auth/login", json={"email": alice.email, "password": PASSWORD}
            )
            assert ok.status_code == 200
    finally:
        account_limiter.reset(account)
        for host in [*hosts, "203.0.113.20"]:
            login_limiter.reset(f"ip:{host}")
            account_network_limiter.reset(f"{account}|net:{host.rsplit('.', 1)[0]}.0/24")


async def test_slowed_sign_ins_are_bounded(
    app: FastAPI, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guessing over many networks waits one at a time; beyond the queue, it is refused."""
    from trameo.api.v1 import auth

    monkeypatch.setattr(auth, "ACCOUNT_DELAY", 0.2)
    monkeypatch.setattr(auth, "MAX_SLOWED", 3)
    account = f"email:{alice.email}"
    for _ in range(account_limiter.limit):
        account_limiter.hit(account)
    hosts = [f"192.0.{n}.9" for n in range(8)]

    async def one(host: str) -> int:
        transport = httpx.ASGITransport(app=app, client=(host, 4000))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            response = await c.post(
                "/api/v1/auth/login", json={"email": alice.email, "password": "mauvais mot"}
            )
            return response.status_code

    try:
        codes = await asyncio.gather(*(one(h) for h in hosts))
        assert sorted(codes) == [401, 401, 401, 429, 429, 429, 429, 429]
    finally:
        account_limiter.reset(account)
        for host in hosts:
            login_limiter.reset(f"ip:{host}")
            account_network_limiter.reset(f"{account}|net:{host.rsplit('.', 1)[0]}.0/24")


async def test_sign_ins_of_an_account_have_a_ceiling(
    app: FastAPI, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#523: past the ceiling of failures for an account, every network included, a
    network where the account never signed in is refused, right password or not; one
    where it recently signed in goes through at once, without waiting."""
    from trameo.api.v1 import auth

    monkeypatch.setattr(auth, "ACCOUNT_DELAY", 5.0)
    account = f"email:{alice.email}"
    right = {"email": alice.email, "password": PASSWORD}
    home = httpx.ASGITransport(app=app, client=("203.0.113.20", 4000))
    other = httpx.ASGITransport(app=app, client=("198.51.100.30", 4000))
    try:
        # The owner signed in from home before the guessing started.
        async with httpx.AsyncClient(transport=home, base_url="http://test") as c:
            assert (await c.post("/api/v1/auth/login", json=right)).status_code == 200
        for _ in range(auth.account_ceiling.limit):
            auth.account_ceiling.hit(account)
            auth.account_limiter.hit(account)
        async with httpx.AsyncClient(transport=other, base_url="http://test") as c:
            refused = await c.post("/api/v1/auth/login", json=right)
            assert refused.status_code == 429
        # From home: no ceiling and no wait (`ACCOUNT_DELAY` would take 5 s).
        start = time.monotonic()
        async with httpx.AsyncClient(transport=home, base_url="http://test") as c:
            assert (await c.post("/api/v1/auth/login", json=right)).status_code == 200
        assert time.monotonic() - start < 2
        # The right password gave the counters back: the other network goes through again.
        async with httpx.AsyncClient(transport=other, base_url="http://test") as c:
            assert (await c.post("/api/v1/auth/login", json=right)).status_code == 200
    finally:
        account_limiter.reset(account)
        auth.account_ceiling.reset(account)
        auth._known.pop(account, None)
        for host in ("203.0.113.20", "198.51.100.30"):
            login_limiter.reset(f"ip:{host}")
            account_network_limiter.reset(f"{account}|net:{host.rsplit('.', 1)[0]}.0/24")


async def test_known_networks_are_bounded() -> None:
    from trameo.api.v1 import auth

    account = "email:bounded@example.org"
    try:
        for n in range(auth.MAX_KNOWN + 5):
            auth._remember(account, f"10.0.{n}.0/24")
        assert len(auth._known[account]) == auth.MAX_KNOWN
        assert auth._is_known(account, f"10.0.{auth.MAX_KNOWN + 4}.0/24")
        assert not auth._is_known(account, "10.0.0.0/24")
    finally:
        auth._known.pop(account, None)


async def test_one_address_cannot_lock_an_account(app: FastAPI, alice: Account) -> None:
    """Failures from one address stop that address, not the account's owner elsewhere."""
    account_limiter.reset(f"email:{alice.email}")
    attacker = httpx.ASGITransport(app=app, client=("203.0.113.7", 4000))
    owner = httpx.ASGITransport(app=app, client=("198.51.100.20", 4000))
    login = {"email": alice.email, "password": "mauvais mot"}
    try:
        async with httpx.AsyncClient(transport=attacker, base_url="http://test") as c:
            for _ in range(login_limiter.limit):
                assert (await c.post("/api/v1/auth/login", json=login)).status_code == 401
            assert (await c.post("/api/v1/auth/login", json=login)).status_code == 429
        async with httpx.AsyncClient(transport=owner, base_url="http://test") as c:
            ok = await c.post(
                "/api/v1/auth/login", json={"email": alice.email, "password": PASSWORD}
            )
            assert ok.status_code == 200
    finally:
        login_limiter.reset("ip:203.0.113.7")
        account_limiter.reset(f"email:{alice.email}")


@pytest.mark.parametrize(
    ("host", "key"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:bbbb::9", "2001:db8:1:2::/64"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("unix-socket", "unix-socket"),
    ],
)
def test_client_ip_key(host: str, key: str) -> None:
    from starlette.requests import Request

    from trameo.api.security import client_ip

    request = Request({"type": "http", "client": (host, 1), "headers": []})
    assert client_ip(request) == key


async def test_request_from_another_origin_is_refused(
    client: httpx.AsyncClient, alice: Account
) -> None:
    response = await client.post(
        "/api/v1/workspaces",
        headers={**alice.headers, "Origin": "https://pirate.exemple"},
        json={"name": "Piège"},
    )
    assert response.status_code == 403


async def test_changing_the_password_closes_the_other_sessions(
    client: httpx.AsyncClient, alice: Account
) -> None:
    account_limiter.reset(f"email:{alice.email}")
    other = (
        await client.post("/api/v1/auth/login", json={"email": alice.email, "password": PASSWORD})
    ).cookies[COOKIE]
    weak = await client.post(
        "/api/v1/me/password",
        headers=alice.headers,
        json={"current_password": PASSWORD, "new_password": "court"},
    )
    assert weak.status_code == 400
    wrong = await client.post(
        "/api/v1/me/password",
        headers=alice.headers,
        json={"current_password": "pas le bon", "new_password": "un nouveau mot de passe"},
    )
    assert wrong.status_code == 400
    ok = await client.post(
        "/api/v1/me/password",
        headers=alice.headers,
        json={"current_password": PASSWORD, "new_password": "un nouveau mot de passe"},
    )
    assert ok.status_code == 204
    assert (await client.get("/api/v1/workspaces", headers=alice.headers)).status_code == 200
    assert (await client.get("/api/v1/workspaces", headers=cookie(other))).status_code == 401

    renamed = await client.patch("/api/v1/me", headers=alice.headers, json={"name": "  Alice  "})
    assert renamed.json()["name"] == "Alice"


async def test_display_preferences(client: httpx.AsyncClient, alice: Account) -> None:
    session = (await client.get("/api/v1/auth/session", headers=alice.headers)).json()
    assert session["user"]["preferences"] == {
        "date_format": "medium",
        "relative_dates": False,
        "emoji_skin_tone": 0,
        "locale": None,
        "time_zone": None,
        "hour_cycle": None,
        "number_format": None,
        "ai_confirm": False,
        "show_properties": False,
        "sidebar_width": 256,
        "scratchpad_days": 7,
        "journal_width": None,
        "scratchpad_width": None,
        "reading_list_width": None,
    }

    changed = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"date_format": "iso"}}
    )
    assert changed.status_code == 200
    assert changed.json()["preferences"] == {
        "date_format": "iso",
        "relative_dates": False,
        "emoji_skin_tone": 0,
        "locale": None,
        "time_zone": None,
        "hour_cycle": None,
        "number_format": None,
        "ai_confirm": False,
        "show_properties": False,
        "sidebar_width": 256,
        "scratchpad_days": 7,
        "journal_width": None,
        "scratchpad_width": None,
        "reading_list_width": None,
    }
    # A single field changes; the name is not touched.
    changed = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"relative_dates": True}}
    )
    assert changed.json()["preferences"] == {
        "date_format": "iso",
        "relative_dates": True,
        "emoji_skin_tone": 0,
        "locale": None,
        "time_zone": None,
        "hour_cycle": None,
        "number_format": None,
        "ai_confirm": False,
        "show_properties": False,
        "sidebar_width": 256,
        "scratchpad_days": 7,
        "journal_width": None,
        "scratchpad_width": None,
        "reading_list_width": None,
    }
    toned = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"emoji_skin_tone": 3}}
    )
    assert toned.json()["preferences"]["emoji_skin_tone"] == 3
    # Properties at the top of pages (#157): hidden by default, kept once shown.
    shown = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"show_properties": True}}
    )
    assert shown.json()["preferences"]["show_properties"] is True
    kept = (await client.get("/api/v1/auth/session", headers=alice.headers)).json()
    assert kept["user"]["preferences"]["show_properties"] is True
    out_of_range = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"emoji_skin_tone": 6}}
    )
    assert out_of_range.status_code == 422
    # Width of the sidebar (#325), within its bounds.
    wide = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"sidebar_width": 352}}
    )
    assert wide.json()["preferences"]["sidebar_width"] == 352
    for width in (120, 900):
        refused = await client.patch(
            "/api/v1/me", headers=alice.headers, json={"preferences": {"sidebar_width": width}}
        )
        assert refused.status_code == 422
    assert changed.json()["name"] == session["user"]["name"]
    again = (await client.get("/api/v1/auth/session", headers=alice.headers)).json()
    assert again["user"]["preferences"]["date_format"] == "iso"

    wrong = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"date_format": "%d"}}
    )
    assert wrong.status_code == 422


async def test_language_and_formats(client: httpx.AsyncClient, alice: Account) -> None:
    """ADR 0027: language and formats are personal; null goes back to the default."""
    chosen = {
        "locale": "fr-CH",
        "time_zone": "Europe/Zurich",
        "hour_cycle": "h12",
        "number_format": "1'234.5",
    }
    changed = await client.patch("/api/v1/me", headers=alice.headers, json={"preferences": chosen})
    assert changed.status_code == 200
    prefs = changed.json()["preferences"]
    assert {k: prefs[k] for k in chosen} == chosen
    reset = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"hour_cycle": None}}
    )
    assert reset.json()["preferences"]["hour_cycle"] is None
    assert reset.json()["preferences"]["locale"] == "fr-CH"
    for wrong in ({"locale": "de-DE"}, {"time_zone": "Mars/Olympus"}, {"number_format": "1_234"}):
        bad = await client.patch("/api/v1/me", headers=alice.headers, json={"preferences": wrong})
        assert bad.status_code == 422, wrong
    instance = (await client.get("/api/v1/instance")).json()
    assert instance["default_locale"] == "en-US"
    assert instance["time_zone"] == "UTC"


# --- Invitations ----------------------------------------------------------------


async def test_invitation_is_single_use(client: httpx.AsyncClient, admin: Account) -> None:
    created = await client.post("/api/v1/invitations", headers=admin.headers, json={"email": None})
    assert created.status_code == 201
    token = created.json()["token"]
    preview = (await client.get(f"/api/v1/invitations/token/{token}")).json()
    assert preview["inviter_name"] == "Admin"
    assert preview["email"] is None

    listed = (await client.get("/api/v1/invitations", headers=admin.headers)).json()
    assert created.json()["id"] in {i["id"] for i in listed}
    assert "token" not in listed[0]

    missing_email = await client.post(
        f"/api/v1/invitations/token/{token}/accept", json={"name": "Zoé", "password": PASSWORD}
    )
    assert missing_email.status_code == 400
    email = f"z{uuid.uuid4().hex[:8]}@exemple.fr"
    accepted = await client.post(
        f"/api/v1/invitations/token/{token}/accept",
        json={"email": email, "name": "Zoé", "password": PASSWORD},
    )
    assert accepted.status_code == 201
    again = await client.post(
        f"/api/v1/invitations/token/{token}/accept",
        json={"email": "autre@exemple.fr", "name": "Autre", "password": PASSWORD},
    )
    assert again.status_code == 400
    assert (await client.get(f"/api/v1/invitations/token/{token}")).status_code == 404

    taken = await client.post("/api/v1/invitations", headers=admin.headers, json={"email": email})
    assert taken.status_code == 409


async def test_only_an_administrator_invites(
    client: httpx.AsyncClient, alice: Account, admin: Account
) -> None:
    assert (
        await client.post("/api/v1/invitations", headers=alice.headers, json={})
    ).status_code == 403
    assert (await client.get("/api/v1/users", headers=alice.headers)).status_code == 403
    users = (await client.get("/api/v1/users", headers=admin.headers)).json()
    assert alice.email in {u["email"] for u in users}

    created = await client.post("/api/v1/invitations", headers=admin.headers, json={})
    revoked = await client.delete(
        f"/api/v1/invitations/{created.json()['id']}", headers=admin.headers
    )
    assert revoked.status_code == 204
    gone = await client.get(f"/api/v1/invitations/token/{created.json()['token']}")
    assert gone.status_code == 404


# --- Workspaces and roles -----------------------------------------------------------


async def test_each_sees_only_their_workspaces(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    mine = (await client.get("/api/v1/workspaces", headers=alice.headers)).json()
    assert [w["id"] for w in mine] == [alice.workspace_id]
    foreign = await client.get(
        f"/api/v1/workspaces/{bob.workspace_id}/pages", headers=alice.headers
    )
    assert foreign.status_code == 404
    anonymous = await client.get("/api/v1/workspaces")
    assert anonymous.status_code == 401


async def test_sharing_a_workspace(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    created = await client.post(
        "/api/v1/workspaces", headers=alice.headers, json={"name": " Projet  X "}
    )
    assert created.status_code == 201
    space = created.json()
    assert space == {**space, "name": "Projet X", "personal": False, "role": "owner"}
    url = f"/api/v1/workspaces/{space['id']}"

    # A shared workspace starts empty.
    assert (await client.get(f"{url}/pages", headers=alice.headers)).json() == []

    added = await client.post(
        f"{url}/members", headers=alice.headers, json={"email": bob.email, "role": "viewer"}
    )
    assert added.status_code == 201
    duplicate = await client.post(
        f"{url}/members", headers=alice.headers, json={"email": bob.email, "role": "editor"}
    )
    assert duplicate.status_code == 409
    nobody = await client.post(
        f"{url}/members",
        headers=alice.headers,
        json={"email": "personne@exemple.fr", "role": "editor"},
    )
    assert nobody.status_code == 404

    bob_spaces = (await client.get("/api/v1/workspaces", headers=bob.headers)).json()
    assert [(w["id"], w["role"]) for w in bob_spaces][1:] == [(space["id"], "viewer")]
    members = (await client.get(f"{url}/members", headers=bob.headers)).json()
    assert {m["email"]: m["role"] for m in members} == {alice.email: "owner", bob.email: "viewer"}

    # A reader does not manage the workspace.
    forbidden = await client.patch(url, headers=bob.headers, json={"name": "À moi"})
    assert forbidden.status_code == 403

    # The last owner can neither leave nor be demoted.
    last = await client.patch(
        f"{url}/members/{alice.user_id}", headers=alice.headers, json={"role": "editor"}
    )
    assert last.status_code == 409
    leave_last = await client.delete(f"{url}/members/{alice.user_id}", headers=alice.headers)
    assert leave_last.status_code == 409

    promoted = await client.patch(
        f"{url}/members/{bob.user_id}", headers=alice.headers, json={"role": "owner"}
    )
    assert promoted.json()["role"] == "owner"
    renamed = await client.patch(url, headers=bob.headers, json={"name": "Projet Y"})
    assert renamed.json()["name"] == "Projet Y"

    # Bob leaves the workspace: he no longer has access.
    left = await client.delete(f"{url}/members/{bob.user_id}", headers=bob.headers)
    assert left.status_code == 204
    assert (await client.get(f"{url}/pages", headers=bob.headers)).status_code == 404


async def test_a_disabled_owner_does_not_count(
    client: httpx.AsyncClient, admin: Account, alice: Account, make_account: MakeAccount
) -> None:
    """#900: a workspace keeps an owner who can sign in."""
    created = await client.post(
        "/api/v1/workspaces", headers=alice.headers, json={"name": "Projet"}
    )
    url = f"/api/v1/workspaces/{created.json()['id']}"
    bob = await make_account()
    added = await client.post(
        f"{url}/members", headers=alice.headers, json={"email": bob.email, "role": "owner"}
    )
    assert added.status_code == 201

    disabled = await client.patch(
        f"/api/v1/users/{bob.user_id}", headers=admin.headers, json={"disabled": True}
    )
    assert disabled.status_code == 200, disabled.text
    mine = f"{url}/members/{alice.user_id}"
    left = await client.delete(mine, headers=alice.headers)
    assert (left.status_code, left.json()["code"]) == (409, "last_owner")
    demoted = await client.patch(mine, headers=alice.headers, json={"role": "editor"})
    assert (demoted.status_code, demoted.json()["code"]) == (409, "last_owner")
    own = (await client.get("/api/v1/me/deletion", headers=alice.headers)).json()
    assert [w["name"] for w in own["owned"]] == ["Projet"]

    # The administrator who deletes the account becomes its owner.
    gone = await client.delete(f"/api/v1/users/{alice.user_id}", headers=admin.headers)
    assert gone.status_code == 204, gone.text
    spaces = (await client.get("/api/v1/workspaces", headers=admin.headers)).json()
    assert ("Projet", "owner") in {(w["name"], w["role"]) for w in spaces}


async def test_personal_workspace_cannot_be_shared(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    bob = await make_account()
    url = f"/api/v1/workspaces/{alice.workspace_id}"
    shared = await client.post(
        f"{url}/members", headers=alice.headers, json={"email": bob.email, "role": "editor"}
    )
    assert shared.status_code == 400
    leave = await client.delete(f"{url}/members/{alice.user_id}", headers=alice.headers)
    assert leave.status_code == 400


async def test_a_member_added_while_the_owner_changes(
    app: FastAPI,
    client: httpx.AsyncClient,
    alice: Account,
    make_account: MakeAccount,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#910: the one being added has just become the only owner."""
    created = await client.post(
        "/api/v1/workspaces", headers=alice.headers, json={"name": "Projet"}
    )
    space = UUID(created.json()["id"])
    bob = await make_account()
    access = app.state.services.access
    grant = access.grant

    async def meanwhile(workspace_id: UUID, user_id: UUID, role: Any) -> None:
        await grant(workspace_id, user_id, "owner")
        await access.revoke(workspace_id, UUID(alice.user_id))
        await grant(workspace_id, user_id, role)

    monkeypatch.setattr(access, "grant", meanwhile)
    added = await client.post(
        f"/api/v1/workspaces/{space}/members",
        headers=alice.headers,
        json={"email": bob.email, "role": "viewer"},
    )
    assert (added.status_code, added.json()["code"]) == (409, "last_owner")


async def test_invitation_to_a_shared_workspace(
    client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    space = (
        await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Famille"})
    ).json()
    guest = await make_account(space["id"], "commenter")
    spaces = (await client.get("/api/v1/workspaces", headers=guest.headers)).json()
    assert [(w["name"], w["role"]) for w in spaces] == [
        ("Testeur's workspace", "owner"),
        ("Famille", "commenter"),
    ]
    personal = await client.post(
        "/api/v1/invitations", headers=admin.headers, json={"workspace_id": admin.workspace_id}
    )
    assert personal.status_code == 400


async def test_adding_members_is_rate_limited_per_account(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    """Each attempt tells whether an address has an account (#159)."""
    bob = await make_account()
    carol = await make_account()
    created = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "A"})
    url = f"/api/v1/workspaces/{created.json()['id']}/members"
    key = f"user:{alice.user_id}"
    try:
        # Successful additions count too.
        added = await client.post(
            url, headers=alice.headers, json={"email": bob.email, "role": "viewer"}
        )
        assert added.status_code == 201
        for i in range(member_limiter.limit - 1):
            probe = await client.post(
                url, headers=alice.headers, json={"email": f"p{i}@exemple.fr", "role": "viewer"}
            )
            assert probe.status_code == 404
        blocked = await client.post(
            url, headers=alice.headers, json={"email": carol.email, "role": "viewer"}
        )
        assert blocked.status_code == 429
        assert blocked.json()["code"] == "too_many_attempts_wait"
        assert 1 <= int(blocked.headers["retry-after"]) <= member_limiter.window

        # Per account: another owner is not blocked.
        other = await client.post("/api/v1/workspaces", headers=bob.headers, json={"name": "B"})
        url_b = f"/api/v1/workspaces/{other.json()['id']}/members"
        ok = await client.post(
            url_b, headers=bob.headers, json={"email": carol.email, "role": "viewer"}
        )
        assert ok.status_code == 201
    finally:
        member_limiter.reset(key, f"user:{bob.user_id}")


def test_retry_after_counts_down_to_the_oldest_hit_in_the_window() -> None:
    limiter = RateLimiter(limit=2, window=60)
    limiter.hit("k")
    limiter.hit("k")
    assert 59 <= limiter.retry_after("k") <= 60
    assert limiter.retry_after("other") == 1


async def test_sessions_expire_after_their_absolute_lifetime(
    app: FastAPI, client: httpx.AsyncClient, alice: Account
) -> None:
    """Daily use extends a session, never beyond 90 days after sign-in (#158)."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import text

    from trameo.identity.service import SESSION_LIFETIME

    services = app.state.services
    me = await client.get("/api/v1/auth/session", headers=alice.headers)
    assert me.json()["user"]["id"] == alice.user_id

    async def age(days: float) -> None:
        # Signed in `days` ago, seen two hours ago: the next visit extends the session.
        now = datetime.now(UTC)
        async with services.engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE sessions SET created_at = :created, last_seen_at = :seen,"
                    " expires_at = :expires WHERE user_id = :user"
                ),
                {
                    "created": now - timedelta(days=days),
                    "seen": now - timedelta(hours=2),
                    "expires": now + timedelta(days=29),
                    "user": alice.user_id,
                },
            )

    await age(89)
    still = await client.get("/api/v1/auth/session", headers=alice.headers)
    assert still.json()["user"]["id"] == alice.user_id
    async with services.engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT created_at, expires_at FROM sessions WHERE user_id = :user"),
                {"user": alice.user_id},
            )
        ).one()
    # Extended up to the absolute lifetime, not 30 days further.
    assert row.expires_at == row.created_at + SESSION_LIFETIME

    await age(91)
    gone = await client.get("/api/v1/auth/session", headers=alice.headers)
    assert gone.json()["user"] is None
    assert await services.identity.purge_expired_sessions() >= 1
    async with services.engine.connect() as conn:
        left = await conn.scalar(
            text("SELECT count(*) FROM sessions WHERE user_id = :user"), {"user": alice.user_id}
        )
    assert left == 0


# --- Attempts counted before the check (#205) -------------------------------------


def test_an_attempt_is_counted_before_the_check_and_given_back() -> None:
    limiter = RateLimiter(limit=2, window=60)
    first = limiter.attempt("k")
    second = limiter.attempt("k")
    assert first is not None
    assert second is not None
    assert limiter.attempt("k") is None
    first.cancel()
    first.cancel()  # a second cancel gives nothing more back
    assert limiter.attempt("k") is not None
    assert limiter.attempt("k") is None


def test_attempt_against_several_limiters_counts_none_when_one_is_full() -> None:
    by_ip = RateLimiter(limit=1, window=60)
    by_account = RateLimiter(limit=5, window=60)
    assert attempt((by_ip, "ip"), (by_account, "acc")) is not None
    assert attempt((by_ip, "ip"), (by_account, "acc")) is None
    assert not by_account.blocked("acc")
    assert len(by_account._recent("acc")) == 1


Route = tuple[str, str, str, dict[str, str], RateLimiter]


def _routes(alice: Account) -> list[Route]:
    """Each route with a password check: method of the identity service it calls, path,
    body, and the limiter that holds it."""
    return [
        (
            "authenticate",
            "/api/v1/auth/login",
            "POST",
            {"email": alice.email, "password": "mauvais mot"},
            login_limiter,
        ),
        (
            "create_first_admin",
            "/api/v1/auth/setup",
            "POST",
            {"setup_code": "AAAA", "email": "x@exemple.fr", "name": "X", "password": PASSWORD},
            login_limiter,
        ),
        (
            "change_password",
            "/api/v1/me/password",
            "POST",
            {"current_password": "mauvais mot", "new_password": "nouveau mot de passe"},
            login_limiter,
        ),
        ("check_password", "/api/v1/me", "DELETE", {"password": "mauvais mot"}, login_limiter),
        (
            "accept_invitation",
            "/api/v1/invitations/token/inconnu/accept",
            "POST",
            {"email": "y@exemple.fr", "name": "Y", "password": PASSWORD},
            accept_limiter,
        ),
    ]


@pytest.mark.parametrize("index", range(5))
async def test_parallel_failures_stay_within_the_limit(
    app: FastAPI, alice: Account, monkeypatch: pytest.MonkeyPatch, index: int
) -> None:
    from trameo.identity import BadSetupCode, InvitationInvalid, WrongPassword

    method, path, verb, body, limiter = _routes(alice)[index]
    failures: dict[str, object] = {
        "authenticate": None,
        "create_first_admin": BadSetupCode("Incorrect setup code"),
        "change_password": WrongPassword("Current password is incorrect"),
        "check_password": False,
        "accept_invitation": InvitationInvalid("Invalid or expired invitation"),
    }
    checks = 0

    async def slow_failure(*args: object, **kwargs: object) -> object:
        nonlocal checks
        checks += 1
        await asyncio.sleep(0.05)
        failure = failures[method]
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(app.state.services.identity, method, slow_failure)
    host = f"192.0.2.{10 + index}"
    keys = (f"ip:{host}", f"email:{alice.email}", f"password:{alice.user_id}")
    for key in keys:
        limiter.reset(key)
        account_limiter.reset(key)
    transport = httpx.ASGITransport(app=app, client=(host, 4000))
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers=alice.headers
        ) as c:
            sent = limiter.limit * 3
            answers = await asyncio.gather(*(c.request(verb, path, json=body) for _ in range(sent)))
        assert checks == limiter.limit
        assert sum(a.status_code == 429 for a in answers) == sent - limiter.limit
    finally:
        for key in keys:
            limiter.reset(key)
            account_limiter.reset(key)


async def test_a_right_password_gives_its_attempt_back(app: FastAPI, alice: Account) -> None:
    host = "192.0.2.40"
    login_limiter.reset(f"ip:{host}")
    account_limiter.reset(f"email:{alice.email}")
    transport = httpx.ASGITransport(app=app, client=(host, 4000))
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            for _ in range(login_limiter.limit + 2):
                ok = await c.post(
                    "/api/v1/auth/login", json={"email": alice.email, "password": PASSWORD}
                )
                assert ok.status_code == 200
    finally:
        login_limiter.reset(f"ip:{host}")


async def test_password_work_is_capped() -> None:
    work = PasswordWork(workers=1, queue=1)
    gate = threading.Event()

    def blocked() -> str:
        gate.wait(5)
        return "done"

    first = asyncio.create_task(work.run(blocked))
    second = asyncio.create_task(work.run(blocked))
    await asyncio.sleep(0.01)
    with pytest.raises(PasswordWorkBusy):
        await work.run(blocked)
    gate.set()
    assert await asyncio.gather(first, second) == ["done", "done"]
    assert work.pending == 0
    assert await work.run(lambda: "again") == "again"


async def test_a_busy_server_answers_503(
    client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    from trameo.identity import credentials

    monkeypatch.setattr(credentials.password_work, "capacity", 0)
    host_key = "ip:127.0.0.1"
    busy = await client.post(
        "/api/v1/auth/login", json={"email": alice.email, "password": PASSWORD}
    )
    assert busy.status_code == 503
    assert busy.json()["code"] == "server_busy"
    assert busy.headers["retry-after"] == "2"
    assert not login_limiter.blocked(host_key)
