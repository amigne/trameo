"""Backup that proves itself (ADR 0012)."""

import hashlib
import json
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from psycopg import AsyncConnection, sql
from psycopg.conninfo import make_conninfo

from tests.conftest import Account
from tests.test_import import PNG, _wait, zip_bytes
from trameo.backup import (
    AlertConfig,
    BackupConfig,
    BackupError,
    BackupService,
    BackupSettings,
    Layout,
    Notifier,
)
from trameo.backup.crypto import (
    CHUNK,
    HEADER,
    TAG,
    CryptoError,
    Sealing,
    new_key_pair,
    new_secret_key,
    sealed_size,
    sealer_from,
)
from trameo.backup.layout import (
    AGE_DUMP,
    DUMP,
    MANIFEST,
    SEALED_DUMP,
    VERIFICATION,
    write_json,
)
from trameo.backup.run import verify_backup
from trameo.backup.signature import Signer, new_signing_key, signer_from
from trameo.core.config import get_settings

PG_DOCKER = Path(__file__).parent / "bin" / "pg-docker"
# Version of the PostgreSQL server of the tests (testcontainers).
PG_MAJOR = 19


def _tool(name: str) -> str:
    """The local PostgreSQL client if it is installed and recent enough for the tests'
    server (PostgreSQL 19), otherwise the one of the official image. CI machines have an
    older client, which pg_dump refuses against a newer server."""
    found = shutil.which(name)
    if found:
        version = subprocess.run(  # noqa: S603  (the local PostgreSQL client)
            [found, "--version"], capture_output=True, text=True, check=False
        ).stdout
        # "pg_dump (PostgreSQL) 16.4 (Ubuntu …)"
        major = re.search(r"\)\s*(\d+)", version)
        if major and int(major.group(1)) >= PG_MAJOR:
            return name
    return f"{PG_DOCKER} {name}"


class _Hook:
    """Simulated alert webhook: keeps the messages received."""

    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            self.received.append(json.loads(request.content))
            return httpx.Response(204)

        return httpx.MockTransport(handle)


def _service(
    root: Path,
    dsn: str,
    files: Path,
    hook: _Hook,
    keep: int = 14,
    sealer: Sealing | None = None,
    readers: tuple[Sealing, ...] = (),
    signer: Signer | None = None,
) -> BackupService:
    settings = BackupSettings(
        backup=BackupConfig(
            dsn=dsn,
            root=root,
            files_dir=files,
            pg_dump=_tool("pg_dump"),
            pg_restore=_tool("pg_restore"),
            sealer=sealer,
            readers=readers,
            signer=signer,
        ),
        alerts=AlertConfig(webhook_url="https://alertes.example/hook"),
        keep=keep,
    )
    return BackupService(settings, Notifier(settings.alerts, transport=hook.transport()))


@pytest.mark.db
async def test_backup_proven_then_restored(
    client: httpx.AsyncClient, alice: Account, migrated: str, tmp_path: Path
) -> None:
    # Some content: two pages and an attached file.
    data = zip_bytes(
        {
            "Coffre/Accueil.md": "# Sauvegarde\n\nUne page à garder. ![[photo.png]]",
            "Coffre/Autre.md": "Texte",
            "Coffre/photo.png": PNG,
        }
    )
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=obsidian&name=s.zip"
    response = await client.post(url, headers=alice.headers, content=data)
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job

    settings = get_settings()
    dsn = settings.database_url_sync
    hook = _Hook()
    root = tmp_path / "backups"
    service = _service(root, dsn, settings.files_dir, hook)

    info = await service.run("manual")
    assert info.status == "ok", info
    names = {c["name"]: c for c in info.checks}
    assert set(names) == {
        "dump",
        "attached files",
        "restore",
        "schema",
        "counts",
        "documents",
    }
    assert all(c["ok"] for c in info.checks), info.checks
    assert info.counts["pages"] >= 2
    assert info.files >= 1
    manifest = json.loads((root / info.name / MANIFEST).read_text())
    assert manifest["copied"], "the first run copies the attached files"
    for sha, _ in manifest["blobs"]:
        assert Layout(root).blob(sha).is_file()
    # The throwaway database was deleted.
    async with await AsyncConnection.connect(dsn) as conn:
        cur = await conn.execute(
            "SELECT count(*) FROM pg_database WHERE datname LIKE 'trameo_verif_%'"
        )
        row = await cur.fetchone()
        assert row is not None
        assert row[0] == 0
    assert service.health().status == "ok"
    assert hook.received == []

    # Second backup: attached files are shared, nothing is copied again.
    second = await service.run("scheduled")
    assert second.status == "ok"
    second_manifest = json.loads((root / second.name / MANIFEST).read_text())
    assert second_manifest["copied"] == []

    # A damaged attached file in the backups folder: the proof fails, and alerts.
    # Its own file: other tests may have left theirs in the database.
    sha = hashlib.sha256(PNG).hexdigest()
    size = next(size for digest, size in manifest["blobs"] if digest == sha)
    Layout(root).blob(sha).write_bytes(b"x" * size)
    broken = await service.verify(second.name)
    assert broken.status == "failed"
    assert "attached files" in (broken.error or "")
    # The damaged file is removed from the backups folder, to be copied again.
    assert not Layout(root).blob(sha).exists()
    assert service.health().status == "failed"
    assert [h["status"] for h in hook.received] == ["problem"]
    assert hook.received[0]["title"] == "Backup failed"
    # The next backup copies it again from the instance: a recovery alert, and the failed
    # backup, now older than a proven backup, is removed.
    third = await service.run("manual")
    assert third.status == "ok"
    assert json.loads((root / third.name / MANIFEST).read_text())["copied"] == [sha]
    assert not (root / second.name).exists()
    assert (await service.verify(info.name)).status == "ok"
    assert [h["status"] for h in hook.received] == ["problem", "resolved"]

    # Restore into another database (the tests' database stays intact) and another folder.
    target = "trameo_restaure"
    async with await AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(target)))
        await conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
    target_dsn = make_conninfo(dsn, dbname=target)
    files = tmp_path / "restored-files"
    restorer = _service(root, target_dsn, files, hook)
    async with await AsyncConnection.connect(dsn) as conn:
        cur = await conn.execute("SELECT id, generation FROM instance")
        before = await cur.fetchone()
    result = await restorer.restore(third.name)
    assert result["files_restored"] == result["files"] >= 1
    async with await AsyncConnection.connect(target_dsn) as conn:
        cur = await conn.execute("SELECT count(*) FROM pages")
        row = await cur.fetchone()
        assert row is not None
        assert row[0] == third.counts["pages"]
        cur = await conn.execute("SELECT id, generation FROM instance")
        after = await cur.fetchone()
    # Same instance, new timeline (ADR 0019).
    assert before is not None
    assert after is not None
    assert after[0] == before[0]
    assert after[1] != before[1]
    assert (files / "sha256" / sha[:2] / sha[2:4] / sha).read_bytes() == PNG
    # A second restore replaces everything, without duplicates.
    await restorer.restore(third.name)
    async with await AsyncConnection.connect(target_dsn) as conn:
        cur = await conn.execute("SELECT count(*) FROM pages")
        row = await cur.fetchone()
        assert row is not None
        assert row[0] == third.counts["pages"]
    async with await AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(target)))


@pytest.mark.db
async def test_attached_file_missing_from_the_instance(
    client: httpx.AsyncClient, alice: Account, tmp_path: Path
) -> None:
    """An attached file expected by the database but missing from the disk: the backup fails.
    The test adds its own file, whatever ran before it (#561)."""
    await _photo(client, alice)
    settings = get_settings()
    hook = _Hook()
    files = tmp_path / "empty-files"
    files.mkdir()
    service = _service(tmp_path / "backups", settings.database_url_sync, files, hook)
    info = await service.run("manual")
    assert info.status == "failed"
    assert "missing" in (info.error or "")
    assert [h["title"] for h in hook.received] == ["Backup failed"]


async def _photo(client: httpx.AsyncClient, alice: Account) -> str:
    data = zip_bytes({"Coffre/Accueil.md": "# Scellé\n\n![[photo.png]]", "Coffre/photo.png": PNG})
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=obsidian&name=s.zip"
    response = await client.post(url, headers=alice.headers, content=data)
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job
    return hashlib.sha256(PNG).hexdigest()


def _nothing_clear(root: Path, name: str, sha: str) -> None:
    """A sealed backup keeps no clear copy: no dump, no attached file, no PNG bytes."""
    folder = root / name
    assert not (folder / DUMP).exists()
    assert (folder / SEALED_DUMP).is_file() or (folder / AGE_DUMP).is_file()
    assert not Layout(root).blob(sha).exists()
    for path in root.rglob("*"):
        if path.is_file():
            assert PNG not in path.read_bytes(), path


@pytest.mark.db
async def test_sealed_with_a_secret_key(
    client: httpx.AsyncClient, alice: Account, migrated: str, tmp_path: Path
) -> None:
    sha = await _photo(client, alice)
    settings = get_settings()
    dsn = settings.database_url_sync
    root = tmp_path / "backups"
    sealer = sealer_from(new_secret_key(), None)
    service = _service(root, dsn, settings.files_dir, _Hook(), sealer=sealer)
    info = await service.run("manual")
    assert info.status == "ok", info.checks
    assert {c["name"] for c in info.checks} >= {"restore", "documents", "sealing"}
    _nothing_clear(root, info.name, sha)
    manifest = json.loads((root / info.name / MANIFEST).read_text())
    assert manifest["sealed"]["mode"] == "secret"
    # Proved again later: the sealed dump is opened, the files' digests computed again.
    again = await service.verify(info.name)
    assert again.status == "ok", again.checks
    assert any(c["name"] == "restore" and c["ok"] for c in again.checks)
    # Another key: the proof says so; no key: the restore refuses.
    other = _service(
        root, dsn, settings.files_dir, _Hook(), sealer=sealer_from(new_secret_key(), None)
    )
    assert (await other.verify(info.name)).status == "failed"
    target = "trameo_restaure_scelle"
    async with await AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(target)))
        await conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
    target_dsn = make_conninfo(dsn, dbname=target)
    files = tmp_path / "restored-files"
    with pytest.raises(BackupError, match="no backup key"):
        await _service(root, target_dsn, files, _Hook()).restore(info.name)
    restorer = _service(root, target_dsn, files, _Hook(), sealer=sealer)
    result = await restorer.restore(info.name)
    assert result["files_restored"] >= 1
    assert (files / "sha256" / sha[:2] / sha[2:4] / sha).read_bytes() == PNG
    async with await AsyncConnection.connect(target_dsn) as conn:
        cur = await conn.execute("SELECT count(*) FROM pages")
        row = await cur.fetchone()
        assert row is not None
        assert row[0] == info.counts["pages"]
    async with await AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(target)))


@pytest.mark.db
@pytest.mark.parametrize("sealed", [False, True])
async def test_only_signed_backups_are_read_back(
    client: httpx.AsyncClient, alice: Account, migrated: str, tmp_path: Path, sealed: bool
) -> None:
    await _photo(client, alice)
    settings = get_settings()
    dsn = settings.database_url_sync
    root = tmp_path / "backups"
    sealer = sealer_from(new_secret_key(), None) if sealed else None
    signer = signer_from(new_signing_key())

    def service(key: Signer | None) -> BackupService:
        return _service(root, dsn, settings.files_dir, _Hook(), sealer=sealer, signer=key)

    mine = service(signer)
    info = await mine.run("manual")
    assert info.status == "ok", info.checks
    # The manifest is signed again once its dump is sealed.
    assert (await mine.verify(info.name)).status == "ok"

    path = root / info.name / MANIFEST
    signed = json.loads(path.read_text())
    unsigned = {k: v for k, v in signed.items() if k != "signature"}
    changed = {**signed, "dump_sha256": "0" * 64}
    foreign = service(signer_from(new_signing_key()))
    for reader, manifest, reason in (
        (mine, unsigned, "not signed"),
        (mine, changed, "its signature differs"),
        (foreign, signed, "another key"),
        (service(None), signed, "TRAMEO_BACKUP_SIGNING_KEY"),
    ):
        path.write_text(json.dumps(manifest))
        with pytest.raises(BackupError, match=reason):
            await reader.verify(info.name)
        # Refused before anything is run: this is the database of the tests.
        with pytest.raises(BackupError, match=reason):
            await reader.restore(info.name)

    # Accepted when asked, without being signed for all that.
    path.write_text(json.dumps(unsigned))
    result = await verify_backup(mine.settings.backup, info.name, allow_unsigned=True)
    assert result["ok"], result
    assert "signature" not in json.loads(path.read_text())


def test_a_signature_covers_the_manifest_and_its_folder() -> None:
    signer = signer_from(f" {new_signing_key()} ")
    assert signer is not None
    signed = signer.sign({"name": "a", "blobs": [["é", 1]]}, "2026-12-01T033000Z")
    assert signer.problem(json.loads(json.dumps(signed)), "2026-12-01T033000Z") is None
    assert "differs" in str(signer.problem(signed, "2026-12-02T033000Z"))
    assert "differs" in str(signer.problem({**signed, "blobs": []}, "2026-12-01T033000Z"))
    broken = {**signed, "signature": {**signed["signature"], "hmac_sha256": None}}
    assert "differs" in str(signer.problem(broken, "2026-12-01T033000Z"))
    assert signer.key.hex() not in repr(signer)
    assert signer_from(None) is None
    assert signer_from(" ") is None
    for wrong in ("tbk-sign-short", new_secret_key(), "tbk-sign-" + "é" * 43):
        with pytest.raises(CryptoError, match="TRAMEO_BACKUP_SIGNING_KEY"):
            signer_from(wrong)


@pytest.mark.db
async def test_sealed_with_a_public_key(
    client: httpx.AsyncClient, alice: Account, migrated: str, tmp_path: Path
) -> None:
    sha = await _photo(client, alice)
    settings = get_settings()
    dsn = settings.database_url_sync
    root = tmp_path / "backups"
    private, public = new_key_pair()
    service = _service(root, dsn, settings.files_dir, _Hook(), sealer=sealer_from(None, public))
    # The proof restores the dump before it is sealed.
    info = await service.run("manual")
    assert info.status == "ok", info.checks
    assert any(c["name"] == "restore" and c["ok"] for c in info.checks)
    _nothing_clear(root, info.name, sha)
    # Proved again without the private key: sizes and digests of the sealed files only.
    again = await service.verify(info.name)
    assert again.status == "ok", again.checks
    assert "not given" in next(c["detail"] for c in again.checks if c["name"] == "restore")
    # The restore needs the private key.
    files = tmp_path / "restored-files"
    with pytest.raises(BackupError, match="TRAMEO_BACKUP_PRIVATE_KEY"):
        await _service(root, dsn, files, _Hook(), sealer=sealer_from(None, public)).restore(
            info.name
        )
    reader = sealer_from(None, public, private)
    assert reader is not None
    proved = await _service(root, dsn, settings.files_dir, _Hook(), sealer=reader).verify(info.name)
    assert any(c["name"] == "documents" and c["ok"] for c in proved.checks), proved.checks


def test_sealed_files_detect_changes(tmp_path: Path) -> None:
    sealer = sealer_from(new_secret_key(), None)
    assert sealer is not None
    for size in (0, 10, CHUNK, CHUNK + 1, 2 * CHUNK + 5):
        clear = tmp_path / f"clear-{size}"
        content = bytes(i % 251 for i in range(size))
        clear.write_bytes(content)
        sealed = tmp_path / f"sealed-{size}"
        assert sealer.seal_file(clear, sealed) == hashlib.sha256(content).hexdigest()
        assert sealed.stat().st_size == sealed_size(size)
        opened = tmp_path / f"opened-{size}"
        sealer.open_file(sealed, opened)
        assert opened.read_bytes() == content
    data = (tmp_path / f"sealed-{CHUNK + 1}").read_bytes()
    for broken in (
        data[:-1],
        data[: HEADER + CHUNK + TAG],
        data[:100] + bytes([data[100] ^ 0xFF]) + data[101:],
    ):
        (tmp_path / "broken").write_bytes(broken)
        with pytest.raises(CryptoError):
            sealer.open_file(tmp_path / "broken", None)
    with pytest.raises(CryptoError):
        sealer_from(new_secret_key(), new_key_pair()[1])
    with pytest.raises(CryptoError, match="does not match"):
        sealer_from(None, new_key_pair()[1], new_key_pair()[0])
    with pytest.raises(CryptoError, match="starting with"):
        sealer_from(new_key_pair()[1], None)


# --- Without a database: status, retention, alerts -------------------------------------------


def _fake(root: Path, name: str, *, ok: bool | None, blobs: list[str] | None = None) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    created = datetime.strptime(name, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=UTC)
    write_json(
        folder / MANIFEST,
        {
            "name": name,
            "kind": "scheduled",
            "created_at": created.isoformat(),
            "counts": {},
            "blobs": [[b, 1] for b in blobs or []],
            "dump_size": 10,
        },
    )
    if ok is not None:
        write_json(
            folder / VERIFICATION,
            {
                "ok": ok,
                "checked_at": created.isoformat(),
                "checks": [],
                "errors": [] if ok else ["counts: x"],
            },
        )


async def test_status_alerts_and_retention(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    hook = _Hook()
    service = _service(root, "postgresql://x@localhost/x", tmp_path, hook, keep=2)
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    assert service.health(now).status == "never"
    assert await service.check(now) is None  # nothing to report before the first backup

    _fake(root, "2026-12-07T033000Z", ok=True, blobs=["a" * 64])
    _fake(root, "2026-12-08T033000Z", ok=True, blobs=["b" * 64])
    _fake(root, "2026-12-09T033000Z", ok=True, blobs=["b" * 64])
    _fake(root, "2026-12-10T033000Z", ok=False)
    for sha in ("a" * 64, "b" * 64):
        path = Layout(root).blob(sha)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")

    # Latest attempt failed: alert once, not twice the same day.
    assert service.health(now).status == "failed"
    assert await service.check(now) == "Backup failed"
    assert await service.check(now + timedelta(hours=2)) is None
    assert await service.check(now + timedelta(hours=25)) == "Backup failed"

    # Retention: 2 proven backups kept; the failure, more recent, stays; the attached file
    # that no backup expects any more is removed.
    removed = service.prune()
    assert removed == ["2026-12-07T033000Z"]
    assert not Layout(root).blob("a" * 64).exists()
    assert Layout(root).blob("b" * 64).exists()

    # A more recent success: the failure is removed, and the status is good again.
    _fake(root, "2026-12-10T120000Z", ok=True)
    assert service.prune() == ["2026-12-08T033000Z", "2026-12-10T033000Z"]
    assert service.health(now + timedelta(hours=1)).status == "ok"
    assert await service.check(now + timedelta(hours=1)) == "Backup restored"

    # Too old: late.
    later = now + timedelta(hours=40)
    health = service.health(later)
    assert health.status == "stale"
    assert "40 h" in health.message
    assert await service.check(later) == "Backup overdue"
    assert [h["status"] for h in hook.received] == [
        "problem",
        "problem",
        "resolved",
        "problem",
    ]


async def test_one_backup_at_a_time(tmp_path: Path) -> None:
    from trameo.backup import BackupBusy

    root = tmp_path / "backups"
    service = _service(root, "postgresql://x@localhost/x", tmp_path, _Hook())
    assert Layout(root).acquire("autre")
    with pytest.raises(BackupBusy):
        await service.run("manual")
    Layout(root).release()


# --- API d'administration -------------------------------------------------------------------


@pytest.mark.db
async def test_backups_api(
    client: httpx.AsyncClient,
    admin: Account,
    alice: Account,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "backups"
    _fake(root, "2026-12-09T033000Z", ok=True)
    monkeypatch.setenv("TRAMEO_BACKUPS_DIR", str(root))
    monkeypatch.setenv("TRAMEO_ALERT_WEBHOOK_URL", "https://alertes.example/hook")
    get_settings.cache_clear()
    try:
        # Reserved for administrators.
        assert (await client.get("/api/v1/admin/backups", headers=alice.headers)).status_code == 403
        response = await client.get("/api/v1/admin/backups", headers=admin.headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] in ("ok", "stale")
        assert body["config"]["alerts"] == ["webhook"]
        assert body["config"]["keep"] == 14
        assert [b["name"] for b in body["backups"]] == ["2026-12-09T033000Z"]
        assert body["backups"][0]["status"] == "ok"

        # "Back up now": one request at a time.
        assert (
            await client.post("/api/v1/admin/backups", headers=alice.headers)
        ).status_code == 403
        first = await client.post("/api/v1/admin/backups", headers=admin.headers)
        assert first.status_code == 202, first.text
        again = await client.post("/api/v1/admin/backups", headers=admin.headers)
        assert again.status_code == 409
    finally:
        async with await AsyncConnection.connect(get_settings().database_url_sync) as conn:
            await conn.execute(
                "DELETE FROM procrastinate_jobs WHERE task_name = 'trameo.backup_now'"
            )
            await conn.commit()
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize("url", ["https://[alerts.example/hook", "https://alerts.example:port/"])
async def test_a_malformed_webhook_does_not_prevent_the_email(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, url: str
) -> None:
    mails: list[str] = []
    config = AlertConfig(webhook_url=url, email="admin@example.org", smtp_host="smtp.example.org")
    notifier = Notifier(config)
    monkeypatch.setattr(notifier, "_mail", lambda title, message: mails.append(title))
    assert await notifier.send("Backup failed", "Detail", "problem") == ["email"]
    assert mails == ["Backup failed"]
    assert "webhook alert failed" in caplog.text


async def test_email_alert(monkeypatch: pytest.MonkeyPatch) -> None:
    import smtplib

    sent: list[Any] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            sent.append(("connexion", host, port))

        def __enter__(self) -> FakeSMTP:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def starttls(self, context: object) -> None:
            sent.append("starttls")

        def login(self, user: str, password: str) -> None:
            sent.append(("login", user))

        def send_message(self, message: Any) -> None:
            sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    config = AlertConfig(
        email="admin@exemple.fr",
        smtp_host="smtp.exemple.fr",
        smtp_user="trameo@exemple.fr",
        smtp_password="secret",  # noqa: S106 (test)
    )
    assert config.channels == ["email"]
    assert await Notifier(config).send("Backup failed", "Détail", "problem") == ["email"]
    assert sent[:3] == [
        ("connexion", "smtp.exemple.fr", 587),
        "starttls",
        ("login", "trameo@exemple.fr"),
    ]
    message = sent[3]
    assert message["Subject"] == "[Trameo] Backup failed"
    assert message["To"] == "admin@exemple.fr"
    assert message["From"] == "trameo@exemple.fr"
    assert message.get_content().strip() == "Détail"


async def test_clear_leftovers_are_removed(tmp_path: Path) -> None:
    """What a killed process leaves in clear next to a sealed backup goes at the next run;
    what is in use, or only misses its proof, stays."""
    import fcntl
    import os

    from trameo.backup.run import (
        BackupConfig,
        forget_interrupted,
        never_sealed,
        remove_clear_leftovers,
        restore_backup,
        verify_backup,
    )

    sealer = sealer_from(new_secret_key(), None)
    assert sealer is not None
    config = BackupConfig(dsn="", root=tmp_path, files_dir=tmp_path, sealer=sealer)
    sealed = {"sealed": {"mode": sealer.mode_name, "key_id": sealer.key_id}}

    def backup(name: str, manifest: dict[str, Any] | None, *files: str) -> Path:
        folder = tmp_path / name
        folder.mkdir()
        if manifest is not None:
            (folder / MANIFEST).write_text(json.dumps(manifest))
        for file in files:
            (folder / file).parent.mkdir(exist_ok=True)
            (folder / file).write_bytes(b"clear")
            os.utime(folder / file, (0, 0))
        return folder

    proved = {**sealed, "dump_sealed_sha256": "0"}
    done = backup("2026-01-01T000000Z", proved, "db.dump.sealed", ".db.dump.ab.open", "db.dump")
    killed = done / ".open-1"
    used = done / ".open-2"
    for place in (killed, used):
        place.mkdir()
        (place / "db.dump").write_bytes(b"clear")
        (place / "lock").touch()
    unproved = backup("2026-01-02T000000Z", sealed, "db.dump")
    halfway = backup("2026-01-01T120000Z", sealed, "db.dump.sealed", "db.dump")
    partial = backup("2026-01-03T000000Z", None, "db.dump")
    clear = backup("2026-01-04T000000Z", {}, "db.dump")
    with (used / "lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert remove_clear_leftovers(config, alone=True) == 4
    assert sorted(p.name for p in done.iterdir()) == [".open-2", "db.dump.sealed", MANIFEST]
    assert (used / "db.dump").exists()
    assert not (partial / "db.dump").exists()
    assert (unproved / "db.dump").exists()
    assert (clear / "db.dump").exists()
    # Sealed, but stopped before the manifest had the digest: sealed again.
    assert never_sealed(config) == [unproved.name, halfway.name]
    # Nothing runs a clear dump found there, whatever its manifest says.
    for found in (unproved, halfway, clear):
        for action in (verify_backup, restore_backup):
            with pytest.raises(BackupError, match="--allow-clear"):
                await action(config, found.name)
    # Never sealed by the instance afterwards: removed once a later backup is proved.
    forget_interrupted(config, [unproved.name])
    assert [p.name for p in unproved.iterdir()] == [MANIFEST]
    assert never_sealed(config) == [halfway.name]

    # Without the lock, what a backup in progress writes stays.
    going = backup("2026-01-05T000000Z", None, "db.dump")
    assert Layout(tmp_path).acquire("scheduled")
    # Only the place whose process is gone by now.
    assert remove_clear_leftovers(config) == 1
    assert not used.exists()
    assert (going / "db.dump").exists()


@pytest.mark.parametrize("sealed", [False, True])
async def test_restore_reads_every_attached_file_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sealed: bool
) -> None:
    """More files than the sample of a proof, two of them faulty: nothing is touched, then
    everything else comes back when asked (#959)."""
    from trameo.backup import run

    sealer = sealer_from(new_secret_key(), None) if sealed else None
    key_id = sealer.key_id if sealer else None
    root, files = tmp_path / "backups", tmp_path / "files"
    config = BackupConfig(dsn="", root=root, files_dir=files, sealer=sealer)
    layout = Layout(root)
    source = tmp_path / "source"
    blobs = []
    for i in range(3 * run.BLOB_SAMPLE):
        data = f"file {i}".encode()
        sha = hashlib.sha256(data).hexdigest()
        source.write_bytes(data)
        if sealer:
            sealer.seal_file(source, layout.blob(sha, key_id))
        else:
            layout.blob(sha).parent.mkdir(parents=True, exist_ok=True)
            layout.blob(sha).write_bytes(data)
        blobs.append([sha, len(data)])
    folder = root / "2026-12-01T033000Z"
    folder.mkdir()
    (folder / "db.dump").write_bytes(b"dump")
    manifest: dict[str, Any] = {
        "blobs": sorted(blobs),
        "copied": [],
        "dump_sha256": hashlib.sha256(b"dump").hexdigest(),
    }
    if sealer:
        manifest["sealed"] = {"mode": sealer.mode_name, "key_id": sealer.key_id}
        run._seal_dump(config, folder, manifest)
    (folder / MANIFEST).write_text(json.dumps(manifest))

    replaced: list[str] = []

    async def restore_dump(_config: BackupConfig, dump: Path) -> None:
        replaced.append(dump.name)

    monkeypatch.setattr(run, "_restore_dump", restore_dump)

    damaged, missing = sorted(blobs)[0][0], sorted(blobs)[1][0]
    path = layout.blob(damaged, key_id)
    content = bytearray(path.read_bytes())
    content[-1] ^= 1
    path.write_bytes(content)
    layout.blob(missing, key_id).unlink()
    for _ in range(2):
        with pytest.raises(BackupError, match="1 missing, 1 damaged"):
            await run.restore_backup(config, folder.name)
    assert replaced == []
    assert not files.exists()
    # The backup may hold the only copy: it stays as it was.
    assert path.read_bytes() == bytes(content)

    # A file of the instance damaged with the right size is replaced too.
    spoiled, size = sorted(blobs)[2]
    held = files / "sha256" / spoiled[:2] / spoiled[2:4] / spoiled
    held.parent.mkdir(parents=True)
    held.write_bytes(b"x" * size)
    result = await run.restore_backup(config, folder.name, skip_faulty_files=True)
    assert len(replaced) == 1
    assert result == {
        "files": len(blobs),
        "files_restored": len(blobs) - 2,
        "files_skipped": 2,
    }
    found = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files.glob("*/*/*/*")}
    assert set(found) == {sha for sha, _ in blobs} - {damaged, missing}
    assert all(name == digest for name, digest in found.items())


@pytest.mark.parametrize("name", ["2026-12-01T033000Z", "../other", ""])
def test_a_name_without_a_backup(tmp_path: Path, name: str) -> None:
    service = _service(tmp_path / "backups", "", tmp_path / "files", _Hook())
    with pytest.raises(BackupError, match="no backup named"):
        service.require(name)


def test_a_proof_keeps_a_damaged_file_the_instance_does_not_have(tmp_path: Path) -> None:
    from trameo.backup import run

    config = BackupConfig(dsn="", root=tmp_path / "backups", files_dir=tmp_path / "files")
    layout = Layout(config.root)
    sha = hashlib.sha256(b"good").hexdigest()
    path = layout.blob(sha)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"baad")
    manifest = {"blobs": [[sha, 4]], "copied": []}
    checks = run._Checks([], [])
    run._check_blobs(config, layout, manifest, checks, every=True)
    assert checks.errors == ["attached files : 1 damaged"]
    assert path.exists()


async def test_an_unreadable_attached_file_counts_as_damaged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing disk raises an error: the other files come back all the same (#997)."""
    from trameo.backup import run

    root, files = tmp_path / "backups", tmp_path / "files"
    config = BackupConfig(dsn="", root=root, files_dir=files)
    layout = Layout(root)
    blobs = []
    for i in range(4):
        data = f"file {i}".encode()
        sha = hashlib.sha256(data).hexdigest()
        layout.blob(sha).parent.mkdir(parents=True, exist_ok=True)
        layout.blob(sha).write_bytes(data)
        blobs.append([sha, len(data)])
    blobs.sort()
    folder = root / "2026-12-01T033000Z"
    folder.mkdir()
    (folder / "db.dump").write_bytes(b"dump")
    manifest = {"blobs": blobs, "copied": [], "dump_sha256": hashlib.sha256(b"dump").hexdigest()}
    (folder / MANIFEST).write_text(json.dumps(manifest))

    # The first file of the backup, and the instance's own copy of the second.
    held = files / "sha256" / blobs[1][0][:2] / blobs[1][0][2:4] / blobs[1][0]
    held.parent.mkdir(parents=True)
    held.write_bytes(b"x" * blobs[1][1])
    unreadable = {layout.blob(blobs[0][0]), held}
    real = run._sha256

    def sha256(path: Path) -> str:
        if path in unreadable:
            raise OSError(5, "Input/output error")
        return real(path)

    async def restore_dump(_config: BackupConfig, _dump: Path) -> None: ...

    monkeypatch.setattr(run, "_sha256", sha256)
    monkeypatch.setattr(run, "_restore_dump", restore_dump)

    checks = run._Checks([], [])
    run._check_blobs(config, layout, manifest, checks, every=True)
    assert checks.errors == ["attached files : 1 damaged"]
    with pytest.raises(BackupError, match="0 missing, 1 damaged"):
        await run.restore_backup(config, folder.name)
    result = await run.restore_backup(config, folder.name, skip_faulty_files=True)
    assert result == {"files": 4, "files_restored": 3, "files_skipped": 1}
    assert real(held) == blobs[1][0]

    # An error that may pass says nothing about the files: none is removed.
    def busy(_path: Path) -> str:
        raise OSError(24, "Too many open files")

    monkeypatch.setattr(run, "_sha256", busy)
    with pytest.raises(OSError, match="Too many"):
        run._check_blobs(config, layout, manifest, run._Checks([], []), every=True)
    assert all(layout.blob(sha).is_file() for sha, _ in blobs)

    # A restore stops there too, and says at which file (#1005).
    def unclean(path: Path) -> str:
        if path == layout.blob(blobs[2][0]):
            raise OSError(117, "Structure needs cleaning")
        return real(path)

    monkeypatch.setattr(run, "_sha256", unclean)
    for skip in (False, True):
        with pytest.raises(BackupError, match=f"{blobs[2][0]} cannot be read: Structure needs"):
            await run.restore_backup(config, folder.name, skip_faulty_files=skip)
