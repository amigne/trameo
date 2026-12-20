"""Bounds on the disk space members can fill (#290)."""

import asyncio
import io
import os
import uuid
import zipfile
from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account
from tests.test_import import _wait, zip_bytes
from trameo.api.storage import MAX_IMPORTS

pytestmark = pytest.mark.db

MB = 1024 * 1024


def _put(account: Account) -> str:
    return f"/api/v1/workspaces/{account.workspace_id}/files/{uuid.uuid4()}?name=f.bin"


def _import(account: Account) -> str:
    return f"/api/v1/workspaces/{account.workspace_id}/imports?source=markdown"


async def test_imports_per_account_are_bounded(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, admin: Account
) -> None:
    jobs = app.state.services.imports
    for _ in range(MAX_IMPORTS):
        await jobs.create(
            uuid.UUID(alice.workspace_id), uuid.UUID(alice.user_id), "markdown", "a", None
        )
    refused = await client.post(
        _import(alice), headers=alice.headers, content=zip_bytes({"Note.md": "x"})
    )
    assert refused.status_code == 429, refused.text
    assert refused.json()["code"] == "too_many_imports"
    assert refused.headers["retry-after"] == "30"
    # Another account is not held back.
    other = await client.post(
        _import(admin), headers=admin.headers, content=zip_bytes({"N.md": "x"})
    )
    assert other.status_code == 202, other.text


async def test_uploads_and_imports_keep_disk_space_free(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app.state.services.settings, "min_free_disk_mb", 10**12)
    upload = await client.put(_put(alice), headers=alice.headers, content=b"data")
    assert upload.status_code == 507, upload.text
    assert upload.json()["code"] == "storage_full"
    archive = await client.post(
        _import(alice), headers=alice.headers, content=zip_bytes({"Note.md": "x"})
    )
    assert archive.status_code == 507
    monkeypatch.setattr(app.state.services.settings, "min_free_disk_mb", 0)
    assert (
        await client.put(_put(alice), headers=alice.headers, content=b"data")
    ).status_code == 201


async def test_storage_quota_per_account(
    app: FastAPI,
    client: httpx.AsyncClient,
    alice: Account,
    admin: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.services.settings, "storage_quota_mb", 1)
    first = await client.put(_put(alice), headers=alice.headers, content=b"a" * (MB // 2 + 10))
    assert first.status_code == 201, first.text
    second = await client.put(_put(alice), headers=alice.headers, content=b"b" * (MB // 2))
    assert second.status_code == 413
    assert second.json()["code"] == "storage_quota_exceeded"
    assert second.json()["params"] == {"quota_mb": 1}
    archive = await client.post(_import(alice), headers=alice.headers, content=b"z" * (MB // 2))
    assert archive.status_code == 413
    assert archive.json()["code"] == "storage_quota_exceeded"

    accounts = {
        a["id"]: a for a in (await client.get("/api/v1/users", headers=admin.headers)).json()
    }
    assert accounts[alice.user_id]["storage_bytes"] == MB // 2 + 10
    assert accounts[alice.user_id]["storage_quota_bytes"] == MB
    assert accounts[admin.user_id]["storage_bytes"] == 0


async def test_the_quota_holds_without_a_length_and_in_parallel(
    app: FastAPI,
    client: httpx.AsyncClient,
    alice: Account,
    admin: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#470: a chunked body (no Content-Length) and parallel uploads stay within the quota."""
    monkeypatch.setattr(app.state.services.settings, "storage_quota_mb", 1)
    services = app.state.services

    async def chunks(size: int) -> AsyncIterator[bytes]:
        for _ in range(size // (64 * 1024)):
            yield b"c" * (64 * 1024)

    streamed = await client.put(_put(alice), headers=alice.headers, content=chunks(5 * MB))
    assert streamed.status_code == 413, streamed.text
    assert streamed.json()["code"] == "storage_quota_exceeded"
    assert (await services.files.used_by([UUID(alice.user_id)]))[UUID(alice.user_id)] == 0

    async def put(i: int) -> int:
        body = bytes([i]) * (MB * 4 // 10)
        response = await client.put(_put(alice), headers=alice.headers, content=body)
        return response.status_code

    codes = await asyncio.gather(*(put(i) for i in range(6)))
    assert sorted(codes) == [201, 201, 413, 413, 413, 413]
    used = (await services.files.used_by([UUID(alice.user_id)]))[UUID(alice.user_id)]
    assert used <= MB


async def test_imported_files_count_against_the_quota(
    app: FastAPI,
    client: httpx.AsyncClient,
    alice: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#524: the files of an import count like uploads; past the quota, they are left out
    and the report says so. The archive itself is small: its files compress well."""
    monkeypatch.setattr(app.state.services.settings, "storage_quota_mb", 1)
    services = app.state.services
    # Partly random, so that the archive stays within the compression ratio allowed.
    files = {f"f{i}.bin": os.urandom(MB // 10) + bytes([i + 1]) * (MB * 2 // 10) for i in range(4)}
    note = "\n\n".join(f"![[{name}]]" for name in files)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("Coffre/Note.md", note)
        for name, data in files.items():
            out.writestr(f"Coffre/{name}", data)
    archive = buffer.getvalue()
    # Within the quota as sent: only its files, once out, go past it.
    assert len(archive) < MB // 2
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=obsidian&name=coffre.zip"
    response = await client.post(url, headers=alice.headers, content=archive)
    assert response.status_code == 202, response.text
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job
    assert job["report"]["files"] == 3
    left_out = [w for w in job["report"]["warnings"] if "Storage quota used up" in w]
    assert left_out == ["Storage quota used up, file ignored: f3.bin"]
    used = (await services.files.used_by([UUID(alice.user_id)]))[UUID(alice.user_id)]
    assert used <= MB
