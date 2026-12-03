"""Sauvegarde qui se prouve (ADR 0012)."""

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
    BackupService,
    BackupSettings,
    Layout,
    Notifier,
)
from trameo.backup.layout import MANIFEST, VERIFICATION, write_json
from trameo.core.config import get_settings

PG_DOCKER = Path(__file__).parent / "bin" / "pg-docker"
# Version of the PostgreSQL server of the tests (testcontainers).
PG_MAJOR = 19


def _tool(name: str) -> str:
    """Le client PostgreSQL local s'il est installé et assez récent pour le serveur des
    tests (PostgreSQL 19), sinon celui de l'image officielle. Les machines de CI ont un
    client plus ancien, que pg_dump refuse face à un serveur plus récent."""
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
    """Webhook d'alerte simulé : garde les messages reçus."""

    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            self.received.append(json.loads(request.content))
            return httpx.Response(204)

        return httpx.MockTransport(handle)


def _service(root: Path, dsn: str, files: Path, hook: _Hook, keep: int = 14) -> BackupService:
    settings = BackupSettings(
        backup=BackupConfig(
            dsn=dsn,
            root=root,
            files_dir=files,
            pg_dump=_tool("pg_dump"),
            pg_restore=_tool("pg_restore"),
        ),
        alerts=AlertConfig(webhook_url="https://alertes.example/hook"),
        keep=keep,
    )
    return BackupService(settings, Notifier(settings.alerts, transport=hook.transport()))


@pytest.mark.db
async def test_sauvegarde_prouvee_puis_restauree(
    client: httpx.AsyncClient, alice: Account, migrated: str, tmp_path: Path
) -> None:
    # Du contenu : deux pages et un fichier joint.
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
        "fichiers joints",
        "restauration",
        "schéma",
        "comptages",
        "documents",
    }
    assert all(c["ok"] for c in info.checks), info.checks
    assert info.counts["pages"] >= 2
    assert info.files >= 1
    manifest = json.loads((root / info.name / MANIFEST).read_text())
    assert manifest["copied"], "le premier passage copie les fichiers joints"
    for sha, _ in manifest["blobs"]:
        assert Layout(root).blob(sha).is_file()
    # La base jetable a été supprimée.
    async with await AsyncConnection.connect(dsn) as conn:
        cur = await conn.execute(
            "SELECT count(*) FROM pg_database WHERE datname LIKE 'trameo_verif_%'"
        )
        row = await cur.fetchone()
        assert row is not None
        assert row[0] == 0
    assert service.health().status == "ok"
    assert hook.received == []

    # Deuxième sauvegarde : les fichiers joints sont partagés, rien n'est recopié.
    second = await service.run("scheduled")
    assert second.status == "ok"
    second_manifest = json.loads((root / second.name / MANIFEST).read_text())
    assert second_manifest["copied"] == []

    # Un fichier joint abîmé dans le dossier des sauvegardes : la preuve échoue, et alerte.
    sha = manifest["blobs"][0][0]
    Layout(root).blob(sha).write_bytes(b"x" * manifest["blobs"][0][1])
    broken = await service.verify(second.name)
    assert broken.status == "failed"
    assert "fichiers joints" in (broken.error or "")
    # Le fichier abîmé est retiré du dossier des sauvegardes, pour être recopié.
    assert not Layout(root).blob(sha).exists()
    assert service.health().status == "failed"
    assert [h["status"] for h in hook.received] == ["problem"]
    assert hook.received[0]["title"] == "Sauvegarde en échec"
    # La sauvegarde suivante le recopie depuis l'instance : alerte de rétablissement, et la
    # sauvegarde en échec, désormais plus ancienne qu'une sauvegarde prouvée, est retirée.
    third = await service.run("manual")
    assert third.status == "ok"
    assert json.loads((root / third.name / MANIFEST).read_text())["copied"] == [sha]
    assert not (root / second.name).exists()
    assert (await service.verify(info.name)).status == "ok"
    assert [h["status"] for h in hook.received] == ["problem", "resolved"]

    # Restauration dans une autre base (la base des tests reste intacte) et un autre dossier.
    target = "trameo_restaure"
    async with await AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(target)))
        await conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
    target_dsn = make_conninfo(dsn, dbname=target)
    files = tmp_path / "fichiers-restaures"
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
    # Une seconde restauration remplace tout, sans doublon.
    await restorer.restore(third.name)
    async with await AsyncConnection.connect(target_dsn) as conn:
        cur = await conn.execute("SELECT count(*) FROM pages")
        row = await cur.fetchone()
        assert row is not None
        assert row[0] == third.counts["pages"]
    async with await AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(target)))


@pytest.mark.db
async def test_fichier_joint_absent_de_l_instance(migrated: str, tmp_path: Path) -> None:
    """Un fichier joint attendu par la base mais absent du disque : la sauvegarde échoue."""
    settings = get_settings()
    hook = _Hook()
    files = tmp_path / "fichiers-vides"
    files.mkdir()
    service = _service(tmp_path / "backups", settings.database_url_sync, files, hook)
    async with await AsyncConnection.connect(settings.database_url_sync) as conn:
        cur = await conn.execute("SELECT count(*) FROM blobs")
        row = await cur.fetchone()
    if row is None or row[0] == 0:
        pytest.skip("aucun fichier joint dans la base de test")
    info = await service.run("manual")
    assert info.status == "failed"
    assert "absent" in (info.error or "")
    assert [h["title"] for h in hook.received] == ["Sauvegarde en échec"]


# --- Sans base : état, rétention, alertes ---------------------------------------------------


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
                "errors": [] if ok else ["comptages : x"],
            },
        )


async def test_etat_alertes_et_retention(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    hook = _Hook()
    service = _service(root, "postgresql://x@localhost/x", tmp_path, hook, keep=2)
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    assert service.health(now).status == "never"
    assert await service.check(now) is None  # rien à signaler avant la première sauvegarde

    _fake(root, "2026-12-07T033000Z", ok=True, blobs=["a" * 64])
    _fake(root, "2026-12-08T033000Z", ok=True, blobs=["b" * 64])
    _fake(root, "2026-12-09T033000Z", ok=True, blobs=["b" * 64])
    _fake(root, "2026-12-10T033000Z", ok=False)
    for sha in ("a" * 64, "b" * 64):
        path = Layout(root).blob(sha)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")

    # Dernière tentative en échec : alerte une fois, pas deux le même jour.
    assert service.health(now).status == "failed"
    assert await service.check(now) == "Sauvegarde en échec"
    assert await service.check(now + timedelta(hours=2)) is None
    assert await service.check(now + timedelta(hours=25)) == "Sauvegarde en échec"

    # Rétention : 2 sauvegardes prouvées gardées ; l'échec, plus récent, reste ; le fichier
    # joint que plus aucune sauvegarde n'attend est retiré.
    removed = service.prune()
    assert removed == ["2026-12-07T033000Z"]
    assert not Layout(root).blob("a" * 64).exists()
    assert Layout(root).blob("b" * 64).exists()

    # Une réussite plus récente : l'échec est retiré, et l'état redevient bon.
    _fake(root, "2026-12-10T120000Z", ok=True)
    assert service.prune() == ["2026-12-08T033000Z", "2026-12-10T033000Z"]
    assert service.health(now + timedelta(hours=1)).status == "ok"
    assert await service.check(now + timedelta(hours=1)) == "Sauvegarde rétablie"

    # Trop vieille : en retard.
    later = now + timedelta(hours=40)
    health = service.health(later)
    assert health.status == "stale"
    assert "40 h" in health.message
    assert await service.check(later) == "Sauvegarde en retard"
    assert [h["status"] for h in hook.received] == [
        "problem",
        "problem",
        "resolved",
        "problem",
    ]


async def test_une_seule_sauvegarde_a_la_fois(tmp_path: Path) -> None:
    from trameo.backup import BackupBusy

    root = tmp_path / "backups"
    service = _service(root, "postgresql://x@localhost/x", tmp_path, _Hook())
    assert Layout(root).acquire("autre")
    with pytest.raises(BackupBusy):
        await service.run("manual")
    Layout(root).release()


# --- API d'administration -------------------------------------------------------------------


@pytest.mark.db
async def test_api_des_sauvegardes(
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
        # Réservé aux administrateurs.
        assert (await client.get("/api/v1/admin/backups", headers=alice.headers)).status_code == 403
        response = await client.get("/api/v1/admin/backups", headers=admin.headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] in ("ok", "stale")
        assert body["config"]["alerts"] == ["webhook"]
        assert body["config"]["keep"] == 14
        assert [b["name"] for b in body["backups"]] == ["2026-12-09T033000Z"]
        assert body["backups"][0]["status"] == "ok"

        # « Sauvegarder maintenant » : une demande à la fois.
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


async def test_alerte_par_courriel(monkeypatch: pytest.MonkeyPatch) -> None:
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
    assert config.channels == ["courriel"]
    assert await Notifier(config).send("Sauvegarde en échec", "Détail", "problem") == ["courriel"]
    assert sent[:3] == [
        ("connexion", "smtp.exemple.fr", 587),
        "starttls",
        ("login", "trameo@exemple.fr"),
    ]
    message = sent[3]
    assert message["Subject"] == "[Trameo] Sauvegarde en échec"
    assert message["To"] == "admin@exemple.fr"
    assert message["From"] == "trameo@exemple.fr"
    assert message.get_content().strip() == "Détail"
