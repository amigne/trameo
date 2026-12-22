"""Backups sealed with age (#590, ADR 0058).

The tests that run age are skipped where it is not installed, except in the CI
(`TRAMEO_TEST_REQUIRE_AGE`), which installs the version of the server image.
"""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from tests.conftest import Account
from tests.test_backup import _Hook, _nothing_clear, _photo, _service
from trameo.backup import BackupError
from trameo.backup.age import (
    AgeSealer,
    age_sealer_from,
    new_identity,
    parse_identity,
    parse_recipients,
)
from trameo.backup.crypto import CryptoError, new_secret_key, sealer_from
from trameo.backup.layout import AGE_DUMP, MANIFEST
from trameo.core.config import get_settings

PQ = "age1pq1" + "q" * 40
CLASSIC = "age1" + "q" * 58


def _require_age() -> None:
    if shutil.which("age") and shutil.which("age-keygen"):
        return
    if os.environ.get("TRAMEO_TEST_REQUIRE_AGE"):
        pytest.fail("age and age-keygen are needed (TRAMEO_TEST_REQUIRE_AGE)")
    pytest.skip("age is not installed")


@pytest.fixture
def keys() -> tuple[str, str]:
    _require_age()
    return new_identity()


def test_settings_accept_post_quantum_recipients_only() -> None:
    assert parse_recipients(f" {PQ},\n{PQ} ") == (PQ,)
    with pytest.raises(CryptoError, match="post-quantum"):
        parse_recipients(f"{PQ},{CLASSIC}")
    with pytest.raises(CryptoError, match="not an age recipient"):
        parse_recipients("tbk-public-abc")
    with pytest.raises(CryptoError, match="no recipient"):
        parse_recipients(" , ")
    key = "AGE-SECRET-KEY-PQ-1" + "Q" * 40
    assert parse_identity(f"# created: now\n# public key: {PQ}\n{key}\n") == key
    with pytest.raises(CryptoError, match="post-quantum identity"):
        parse_identity("AGE-SECRET-KEY-1" + "Q" * 58)
    with pytest.raises(CryptoError, match="needs TRAMEO_BACKUP_RECIPIENTS"):
        age_sealer_from(None, key)
    assert age_sealer_from(None, None) is None
    # The id names the recipients, whatever their order.
    other = "age1pq1" + "p" * 40
    assert AgeSealer((PQ, other)).key_id == AgeSealer((other, PQ)).key_id != AgeSealer((PQ,)).key_id


def test_age_files_open_with_the_cli_and_detect_changes(
    tmp_path: Path, keys: tuple[str, str]
) -> None:
    identity, recipient = keys
    assert recipient.startswith("age1pq1")
    sealer = AgeSealer((recipient,), identity)
    sealer.check()
    for size in (0, 10, 64 * 1024, 64 * 1024 + 1, 3 * 64 * 1024 + 5):
        clear = tmp_path / f"clear-{size}"
        content = bytes(i % 251 for i in range(size))
        clear.write_bytes(content)
        sealed = tmp_path / f"sealed-{size}.age"
        assert sealer.seal_file(clear, sealed) == hashlib.sha256(content).hexdigest()
        assert sealed.stat().st_size == sealer.sealed_size(size)
        assert sealer.open_file(sealed, None) == hashlib.sha256(content).hexdigest()
        # Opened without Trameo, as the backup guide says.
        key = tmp_path / "key.txt"
        key.write_text(identity + "\n")
        opened = subprocess.run(  # noqa: S603
            ["age", "-d", "-i", str(key), str(sealed)],  # noqa: S607
            capture_output=True,
            check=True,
        ).stdout
        assert opened == content
    data = (tmp_path / f"sealed-{64 * 1024 + 1}.age").read_bytes()
    for broken in (data[:-1], data[:-20], data[:-100] + bytes([data[-100] ^ 1]) + data[-99:]):
        (tmp_path / "broken").write_bytes(broken)
        with pytest.raises(CryptoError):
            sealer.open_file(tmp_path / "broken", None)
    # Sealed for others; another identity; no identity.
    other_identity, other_recipient = new_identity()
    with pytest.raises(CryptoError):
        AgeSealer((recipient,), other_identity).open_file(tmp_path / "sealed-10.age", None)
    with pytest.raises(CryptoError, match="identity is needed"):
        AgeSealer((recipient,)).open_file(tmp_path / "sealed-10.age", None)
    with pytest.raises(CryptoError, match="not one of"):
        AgeSealer((other_recipient,), identity).check()
    # Two recipients: either identity opens.
    both = AgeSealer((recipient, other_recipient), other_identity)
    both.seal_file(tmp_path / "clear-10", tmp_path / "both.age")
    assert AgeSealer((recipient,), identity).open_file(tmp_path / "both.age", None)
    assert both.open_file(tmp_path / "both.age", None)


@pytest.mark.db
async def test_sealed_with_age(
    client: httpx.AsyncClient,
    alice: Account,
    migrated: str,
    tmp_path: Path,
    keys: tuple[str, str],
) -> None:
    identity, recipient = keys
    sha = await _photo(client, alice)
    settings = get_settings()
    dsn = settings.database_url_sync
    root = tmp_path / "backups"
    sealer = AgeSealer((recipient,))
    service = _service(root, dsn, settings.files_dir, _Hook(), sealer=sealer)
    # Without the identity: the proof restores the dump before it is sealed.
    info = await service.run("manual")
    assert info.status == "ok", info.checks
    assert {c["name"] for c in info.checks} >= {"restore", "documents", "sealing"}
    _nothing_clear(root, info.name, sha)
    manifest = json.loads((root / info.name / MANIFEST).read_text())
    assert manifest["sealed"] == {"mode": "age", "key_id": sealer.key_id}
    # The dump opens with the age CLI alone.
    key = tmp_path / "key.txt"
    key.write_text(identity + "\n")
    dump = await asyncio.to_thread(
        lambda: (
            subprocess.run(  # noqa: S603
                ["age", "-d", "-i", str(key), str(root / info.name / AGE_DUMP)],  # noqa: S607
                capture_output=True,
                check=True,
            ).stdout
        )
    )
    assert hashlib.sha256(dump).hexdigest() == manifest["dump_sha256"]
    # Proved again without the identity: sizes and digests of the sealed files only.
    again = await service.verify(info.name)
    assert again.status == "ok", again.checks
    assert "not given" in next(c["detail"] for c in again.checks if c["name"] == "restore")
    files = tmp_path / "restored-files"
    with pytest.raises(BackupError, match="TRAMEO_BACKUP_IDENTITY"):
        await _service(root, dsn, files, _Hook(), sealer=sealer).restore(info.name)
    # With the identity: proved again in full.
    reader = AgeSealer((recipient,), identity)
    proved = await _service(root, dsn, settings.files_dir, _Hook(), sealer=reader).verify(info.name)
    assert proved.status == "ok", proved.checks
    assert any(c["name"] == "documents" and c["ok"] for c in proved.checks), proved.checks


@pytest.mark.db
async def test_former_backups_read_after_moving_to_age(
    client: httpx.AsyncClient,
    alice: Account,
    migrated: str,
    tmp_path: Path,
    keys: tuple[str, str],
) -> None:
    identity, recipient = keys
    await _photo(client, alice)
    settings = get_settings()
    dsn = settings.database_url_sync
    root = tmp_path / "backups"
    former = sealer_from(new_secret_key(), None)
    assert former is not None
    old = await _service(root, dsn, settings.files_dir, _Hook(), sealer=former).run("manual")
    assert old.status == "ok", old.checks
    # Moved to age, the former key kept to read back: both backups are proved.
    service = _service(
        root,
        dsn,
        settings.files_dir,
        _Hook(),
        sealer=AgeSealer((recipient,), identity),
        readers=(former,),
    )
    new = await service.run("manual")
    assert new.status == "ok", new.checks
    again = await service.verify(old.name)
    assert again.status == "ok", again.checks
    assert any(c["name"] == "documents" and c["ok"] for c in again.checks), again.checks
    # Without the former key, the older backup says which key it needs.
    alone = _service(
        root, dsn, settings.files_dir, _Hook(), sealer=AgeSealer((recipient,), identity)
    )
    assert (await alone.verify(old.name)).status == "failed"
