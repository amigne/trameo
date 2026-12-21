"""Open sessions (#148) and sessions that end while connected (#209)."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from tests.conftest import PASSWORD, Account
from trameo.api import sync as sync_api
from trameo.api.security import COOKIE
from trameo.api.v1.auth import account_limiter

pytestmark = pytest.mark.db


async def _sign_in(client: httpx.AsyncClient, email: str, agent: str) -> str:
    account_limiter.reset(f"email:{email}")
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={"User-Agent": agent},
    )
    assert response.status_code == 200, response.text
    return response.cookies[COOKIE]


def _cookie(token: str) -> dict[str, str]:
    return {"Cookie": f"{COOKIE}={token}"}


async def test_list_and_sign_out_other_sessions(client: httpx.AsyncClient, alice: Account) -> None:
    phone = await _sign_in(client, alice.email, "Phone browser")
    laptop = await _sign_in(client, alice.email, "Laptop browser")

    listed = (await client.get("/api/v1/me/sessions", headers=_cookie(laptop))).json()
    assert len(listed) == 3  # the invitation's session, the phone, the laptop
    current = [s for s in listed if s["current"]]
    assert [s["user_agent"] for s in current] == ["Laptop browser"]
    assert all(len(s["id"]) == 32 for s in listed)
    phone_id = next(s["id"] for s in listed if s["user_agent"] == "Phone browser")

    # This session ends with sign-out, not from the list.
    refused = await client.delete(
        f"/api/v1/me/sessions/{current[0]['id']}", headers=_cookie(laptop)
    )
    assert refused.status_code == 400
    assert refused.json()["code"] == "current_session"
    missing = await client.delete("/api/v1/me/sessions/" + "0" * 32, headers=_cookie(laptop))
    assert missing.status_code == 404

    closed = await client.delete(f"/api/v1/me/sessions/{phone_id}", headers=_cookie(laptop))
    assert closed.status_code == 204
    assert (await client.get("/api/v1/auth/session", headers=_cookie(phone))).json()["user"] is None
    assert len((await client.get("/api/v1/me/sessions", headers=_cookie(laptop))).json()) == 2

    # Closing the other sessions keeps only this one: the account's first session ends too.
    others = await client.delete("/api/v1/me/sessions", headers=_cookie(laptop))
    assert others.status_code == 204
    left = (await client.get("/api/v1/me/sessions", headers=_cookie(laptop))).json()
    assert [s["current"] for s in left] == [True]
    assert (await client.get("/api/v1/auth/session", headers=alice.headers)).json()["user"] is None


async def test_sessions_of_another_account_are_out_of_reach(
    client: httpx.AsyncClient, alice: Account, admin: Account
) -> None:
    mine = (await client.get("/api/v1/me/sessions", headers=alice.headers)).json()
    theirs = (await client.get("/api/v1/me/sessions", headers=admin.headers)).json()
    assert not {s["id"] for s in mine} & {s["id"] for s in theirs}
    target = theirs[0]["id"]
    assert (
        await client.delete(f"/api/v1/me/sessions/{target}", headers=alice.headers)
    ).status_code == 404


async def test_sync_connection_closes_when_its_session_expires(
    app: FastAPI,
    client: httpx.AsyncClient,
    server_url: str,
    alice: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#209: checked while connected; the client is told to sign in (4401)."""
    monkeypatch.setattr(sync_api, "SESSION_CHECK_SECONDS", 0.2)
    token = await _sign_in(client, alice.email, "Tab left open")
    async with connect(server_url, additional_headers=_cookie(token)) as ws:
        await asyncio.sleep(0.5)  # a check passes: the session is valid
        engine = app.state.services.engine
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE sessions SET expires_at = :t WHERE user_agent = 'Tab left open'"),
                {"t": datetime.now(UTC) - timedelta(seconds=1)},
            )
        with pytest.raises(ConnectionClosed) as info:
            await asyncio.wait_for(ws.recv(), timeout=5)
    assert info.value.rcvd is not None
    assert info.value.rcvd.code == 4401


async def test_expired_sessions_are_purged_on_a_schedule(app: FastAPI, alice: Account) -> None:
    from trameo.jobs.app import sessions_purge

    services = app.state.services
    async with services.engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO sessions (token_hash, user_id, created_at, last_seen_at,"
                " expires_at) VALUES (:h, :u, :t, :t, :t)"
            ),
            {"h": b"x" * 32, "u": alice.user_id, "t": datetime.now(UTC) - timedelta(days=40)},
        )
    await sessions_purge.func(0)
    async with services.engine.connect() as conn:
        left = await conn.scalar(
            text("SELECT count(*) FROM sessions WHERE token_hash = :h"), {"h": b"x" * 32}
        )
    assert left == 0
