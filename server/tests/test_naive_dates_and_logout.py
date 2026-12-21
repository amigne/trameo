"""Dates without a time zone are refused, not a 500; logout never takes a token (#554)."""

from uuid import uuid4

import httpx
import pytest

from tests.conftest import Account

pytestmark = pytest.mark.db

NAIVE = "2026-12-01T10:00:00"
AWARE = "2026-12-01T10:00:00+01:00"


async def test_naive_dates_are_refused(client: httpx.AsyncClient, alice: Account) -> None:
    token = await client.post(
        "/api/v1/me/tokens",
        headers=alice.headers,
        json={"name": "Script", "access": "read", "expires_at": NAIVE},
    )
    assert token.status_code == 422, token.text
    period = {"start": NAIVE, "end": "2026-12-02T10:00:00"}
    for path in (f"/api/v1/pages/{uuid4()}/history/changes", "/api/v1/me/activity"):
        query = {**period, "author": alice.user_id} if "history" in path else period
        answer = await client.get(path, params=query, headers=alice.headers)
        assert answer.status_code == 422, (path, answer.text)

    dated = await client.post(
        "/api/v1/me/tokens",
        headers=alice.headers,
        json={"name": "Script", "access": "read", "expires_at": "2099-12-01T10:00:00+01:00"},
    )
    assert dated.status_code == 201, dated.text
    activity = await client.get(
        "/api/v1/me/activity",
        params={"start": AWARE, "end": "2026-12-02T10:00:00+01:00"},
        headers=alice.headers,
    )
    assert activity.status_code == 200, activity.text


async def test_logout_refuses_a_token(client: httpx.AsyncClient, alice: Account) -> None:
    created = await client.post(
        "/api/v1/me/tokens", headers=alice.headers, json={"name": "Script", "access": "write"}
    )
    assert created.status_code == 201, created.text
    bearer = {"Authorization": f"Bearer {created.json()['token']}"}

    refused = await client.post("/api/v1/auth/logout", headers=bearer)
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "session_required"
    # The token was not signed out by mistake: it works, as before.
    still = await client.get("/api/v1/workspaces", headers=bearer)
    assert still.status_code == 200, still.text
