"""Bounds on the disk space members can fill (#290)."""

import asyncio
import io
import os
import uuid
import zipfile
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map

from tests.conftest import Account
from tests.test_import import PNG, _wait, zip_bytes
from trameo.api.storage import MAX_IMPORTS
from trameo.core import disk
from trameo.files.storage import LocalStorage
from trameo.jobs.exports import WorkspaceArchive, write_zip
from trameo.transfer.archive import Archive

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


async def test_the_disk_is_looked_at_while_content_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is written is not known at the start: an archive holds more than its size."""
    free = 100 * MB
    monkeypatch.setattr(disk, "_reserve", 60 * MB)
    monkeypatch.setattr(disk, "free_bytes", lambda folder: free)

    async def body() -> AsyncIterator[bytes]:
        nonlocal free
        for _ in range(100):
            yield bytes(MB)
            free -= MB

    storage = LocalStorage(tmp_path / "files")
    with pytest.raises(disk.DiskFull):
        await storage.stage(body(), 1000 * MB)
    assert free > 40 * MB
    assert list((tmp_path / "files" / "tmp").iterdir()) == []

    # A part of an archive, uncompressed next to it.
    free = 61 * MB
    part = zip_bytes({"Note.md": "x" * (3 * MB)})
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w") as archive:
        archive.writestr("Part-1.zip", part)
    path = tmp_path / "parts.zip"
    path.write_bytes(outer.getvalue())
    Archive(path).close()
    free = 59 * MB
    with pytest.raises(disk.DiskFull):
        Archive(path)


async def test_an_import_stops_before_the_disk_is_full(
    client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = zip_bytes({"Note.md": "![](a.png)", "a.png": PNG})
    monkeypatch.setattr(disk, "_reserve", 10**18)
    sent = await client.post(_import(alice), headers=alice.headers, content=archive)
    assert sent.status_code == 202, sent.text
    job = await _wait(client, alice, sent.json()["id"])
    assert job["status"] == "failed"
    assert job["error_code"] == "storage_full"


async def test_an_import_checks_rights_when_its_turn_comes(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity = app.state.services.identity
    get_user = identity.get_user

    async def disabled(user_id: UUID) -> Any:
        return replace(await get_user(user_id), disabled=True)

    monkeypatch.setattr(identity, "get_user", disabled)
    sent = await client.post(
        _import(alice), headers=alice.headers, content=zip_bytes({"Note.md": "x"})
    )
    assert sent.status_code == 202, sent.text
    job = await _wait(client, alice, sent.json()["id"])
    assert job["status"] == "failed"
    assert job["error_code"] == "import_refused"


async def test_a_number_too_large_does_not_stop_the_imports(
    client: httpx.AsyncClient, alice: Account
) -> None:
    note = f"---\nid: 12345678901234567890\nhuge: {'9' * 400}\n---\n\nText"
    for name in ("Large.md", "After.md"):
        sent = await client.post(
            _import(alice), headers=alice.headers, content=zip_bytes({name: note})
        )
        job = await _wait(client, alice, sent.json()["id"])
        assert job["status"] == "done", job


async def test_a_fault_of_the_document_library_fails_only_its_import(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    def panic(*args: Any, **kwargs: Any) -> None:
        Map({"n": 2**70})
        doc: Doc[Any] = Doc()
        doc.get("m", type=Map)["n"] = 2**70

    with monkeypatch.context() as patch:
        patch.setattr("trameo.api.importer.people_questions", panic)
        sent = await client.post(
            _import(alice), headers=alice.headers, content=zip_bytes({"Note.md": "x"})
        )
        job = await _wait(client, alice, sent.json()["id"])
        assert job["error_code"] == "import_failed"
    sent = await client.post(
        _import(alice), headers=alice.headers, content=zip_bytes({"Note.md": "x"})
    )
    assert (await _wait(client, alice, sent.json()["id"]))["status"] == "done"


async def test_an_export_keeps_disk_space_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "video.mp4"
    source.write_bytes(os.urandom(20 * MB))
    archive = WorkspaceArchive()
    archive.files["video.mp4"] = source
    target = tmp_path / "out" / "a.zip"
    assert write_zip(archive, target) > 20 * MB
    with zipfile.ZipFile(target) as made:
        assert made.testzip() is None
    target.unlink()
    monkeypatch.setattr(disk, "_reserve", 60 * MB)
    free = iter([70 * MB, 65 * MB])
    monkeypatch.setattr(disk, "free_bytes", lambda folder: next(free, 59 * MB))
    with pytest.raises(disk.DiskFull):
        write_zip(archive, target)
    assert list(target.parent.iterdir()) == []
