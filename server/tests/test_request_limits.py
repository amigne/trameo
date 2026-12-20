"""Size limit of request bodies (#539)."""

import json
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account
from trameo.api.limits import MAX_REQUEST_BYTES, STREAMED

OVER = MAX_REQUEST_BYTES + 1


# --- Without a database ---------------------------------------------------------


def test_streamed_routes() -> None:
    workspace, file_id = uuid.uuid4(), uuid.uuid4()
    for path in (
        f"/api/v1/workspaces/{workspace}/files/{file_id}",
        f"/api/v1/workspaces/{workspace}/imports",
        "/api/v1/workspace-imports",
        "/api/v1/admin/modules/inspect",
    ):
        assert STREAMED.match(path), path
    for path in (
        f"/api/v1/workspaces/{workspace}/imports/notion",
        f"/api/v1/workspaces/{workspace}/pages",
        "/api/v1/auth/login",
        "/api/v1/admin/modules/inspect-url",
        f"/api/v1/workspaces/{workspace}/files/{file_id}/x",
        "/api/mcp",
    ):
        assert not STREAMED.match(path), path


# --- API --------------------------------------------------------------------------


def _login_body(size: int) -> bytes:
    body = json.dumps({"email": "nobody@example.org", "password": "x" * 8, "pad": ""})
    return body[:-2].encode() + b"a" * (size - len(body)) + b'"}'


def _refused(response: httpx.Response) -> None:
    assert response.status_code == 413
    assert response.json()["code"] == "request_too_large"


@pytest.mark.db
async def test_large_body_refused_before_sign_in(client: httpx.AsyncClient) -> None:
    body = _login_body(OVER)
    assert len(body) == OVER
    response = await client.post(
        "/api/v1/auth/login", content=body, headers={"Content-Type": "application/json"}
    )
    _refused(response)


@pytest.mark.db
async def test_large_body_without_length_refused(client: httpx.AsyncClient) -> None:
    body = _login_body(OVER)

    async def chunks() -> AsyncIterator[bytes]:
        for start in range(0, len(body), 1024 * 1024):
            yield body[start : start + 1024 * 1024]

    response = await client.post(
        "/api/v1/auth/login", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert "content-length" not in response.request.headers
    _refused(response)


@pytest.mark.db
async def test_body_at_the_limit_is_read(client: httpx.AsyncClient) -> None:
    # A route that counts no sign-in attempt: the body is read, then the session is missing.
    body = json.dumps({"name": ""}).encode()
    body = body[:-2] + b"a" * (MAX_REQUEST_BYTES - len(body)) + b'"}'
    assert len(body) == MAX_REQUEST_BYTES
    response = await client.post(
        "/api/v1/workspaces", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 401


@pytest.mark.db
async def test_large_body_refused_with_a_session(client: httpx.AsyncClient, alice: Account) -> None:
    response = await client.post(
        "/api/mcp",
        headers={**alice.headers, "Content-Type": "application/json"},
        content=b"[" + b" " * OVER + b"]",
    )
    _refused(response)


@pytest.mark.db
async def test_streamed_upload_keeps_its_own_limit(
    app: FastAPI, client: httpx.AsyncClient, alice: Account
) -> None:
    assert app.state.services.settings.max_upload_bytes > OVER
    response = await client.put(
        f"/api/v1/workspaces/{alice.workspace_id}/files/{uuid.uuid4()}?name=big.bin",
        headers=alice.headers,
        content=b"\x00" * OVER,
    )
    assert response.status_code == 201, response.text
