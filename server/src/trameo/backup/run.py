"""Faire une sauvegarde, puis la prouver en la restaurant (ADR 0012)."""

import asyncio
import contextlib
import hashlib
import logging
import os
import random
import secrets
import shlex
import shutil
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pycrdt import Doc, XmlFragment

from trameo import __version__
from trameo.backup.layout import (
    DUMP,
    FAILURE,
    MANIFEST,
    VERIFICATION,
    Layout,
    read_json,
    write_json,
)
from trameo.blocks import fragment_to_json

logger = logging.getLogger(__name__)

FORMAT = 1
# Tables comptées au moment du dump, puis dans la base restaurée.
TABLES = (
    "users",
    "workspaces",
    "acl_entries",
    "invitations",
    "pages",
    "page_owners",
    "tags",
    "page_tags",
    "doc_updates",
    "doc_snapshots",
    "blobs",
    "attachments",
    "attachment_refs",
    "import_jobs",
)
MAX_DOCS = 1000
BLOB_SAMPLE = 50
_CHUNK = 1024 * 1024


class BackupError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class BackupConfig:
    dsn: str
    """Connexion psycopg à la base de l'instance (`postgresql://…`)."""
    root: Path
    files_dir: Path
    pg_dump: str = "pg_dump"
    pg_restore: str = "pg_restore"


# --- Outils ---------------------------------------------------------------------------------


def _pg_env(dsn: str) -> tuple[dict[str, str], str]:
    """Variables `PG*` pour les outils PostgreSQL (le mot de passe hors de la ligne de
    commande, invisible dans `ps`), et le nom de la base."""
    params = conninfo_to_dict(dsn)
    env = dict(os.environ)
    for key, var in (("host", "PGHOST"), ("port", "PGPORT"), ("user", "PGUSER")):
        if params.get(key):
            env[var] = str(params[key])
    if params.get("password"):
        env["PGPASSWORD"] = str(params["password"])
    return env, str(params.get("dbname") or "")


async def _run(command: str, args: Sequence[str], env: dict[str, str]) -> None:
    proc = await asyncio.create_subprocess_exec(
        *shlex.split(command),
        *args,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        detail = (err or out).decode("utf-8", "replace").strip().splitlines()[-5:]
        raise BackupError(f"{Path(shlex.split(command)[0]).name} a échoué : {' / '.join(detail)}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_hashed(source: Path, target: Path) -> str:
    """Copie `source` vers `target` (via un fichier temporaire) et renvoie son empreinte."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
    digest = hashlib.sha256()
    try:
        with source.open("rb") as src, tmp.open("wb") as dst:
            while chunk := src.read(_CHUNK):
                digest.update(chunk)
                dst.write(chunk)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return digest.hexdigest()


def _source_blob(files_dir: Path, sha256: str) -> Path:
    return files_dir / "sha256" / sha256[:2] / sha256[2:4] / sha256


async def _scalar(conn: AsyncConnection[Any], query: str) -> Any:
    cur = await conn.execute(query)
    row = await cur.fetchone()
    return None if row is None else row[0]


async def _counts(conn: AsyncConnection[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in TABLES:
        if await _scalar(conn, f"SELECT to_regclass('public.{table}') IS NOT NULL"):
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            cur = await conn.execute(query)
            row = await cur.fetchone()
            counts[table] = int(row[0]) if row else 0
    return counts


# --- Sauvegarde -----------------------------------------------------------------------------


async def create_backup(config: BackupConfig, kind: str, now: datetime | None = None) -> str:
    """Écrit une sauvegarde complète et renvoie son nom. En cas d'échec, le dossier garde un
    `failure.json` et l'erreur est relevée."""
    layout = Layout(config.root)
    started = time.monotonic()
    created = (now or datetime.now(UTC)).astimezone(UTC)
    folder = layout.new_dir(created)
    try:
        manifest = await _dump(config, folder, created)
        manifest["kind"] = kind
        copied, copied_size = await asyncio.to_thread(_copy_blobs, config, layout, manifest)
        manifest["copied"] = copied
        manifest["copied_size"] = copied_size
        manifest["duration_s"] = round(time.monotonic() - started, 1)
        write_json(folder / MANIFEST, manifest)
    except Exception as exc:
        write_json(
            folder / FAILURE,
            {"kind": kind, "error": str(exc), "failed_at": datetime.now(UTC).isoformat()},
        )
        raise
    logger.info(
        "sauvegarde %s écrite : %s octets de dump, %d fichiers copiés",
        folder.name,
        manifest["dump_size"],
        len(copied),
    )
    return folder.name


async def _dump(config: BackupConfig, folder: Path, created: datetime) -> dict[str, Any]:
    env, dbname = _pg_env(config.dsn)
    target = folder / DUMP
    async with await AsyncConnection.connect(config.dsn) as conn, conn.transaction():
        # Une seule image : comptages, fichiers attendus et dump voient le même état.
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot = await _scalar(conn, "SELECT pg_export_snapshot()")
        schema = None
        if await _scalar(conn, "SELECT to_regclass('public.alembic_version') IS NOT NULL"):
            schema = await _scalar(conn, "SELECT version_num FROM alembic_version")
        server = await _scalar(conn, "SHOW server_version")
        counts = await _counts(conn)
        blobs: list[list[Any]] = []
        if "blobs" in counts:
            cur = await conn.execute("SELECT sha256, size FROM blobs ORDER BY sha256")
            blobs = [[str(sha), int(size)] for sha, size in await cur.fetchall()]
        await _run(
            config.pg_dump,
            [
                "--format=custom",
                f"--snapshot={snapshot}",
                "--no-owner",
                f"--file={target}",
                f"--dbname={dbname}",
            ],
            env,
        )
    return {
        "format": FORMAT,
        "name": folder.name,
        "created_at": created.isoformat(),
        "trameo_version": __version__,
        "schema_version": schema,
        "postgres_version": server,
        "dump_sha256": await asyncio.to_thread(_sha256, target),
        "dump_size": target.stat().st_size,
        "counts": counts,
        "blobs": blobs,
    }


def _copy_blobs(
    config: BackupConfig, layout: Layout, manifest: dict[str, Any]
) -> tuple[list[str], int]:
    """Copie les fichiers joints que le dossier des sauvegardes n'a pas encore. L'empreinte
    est vérifiée pendant la copie : un fichier abîmé sur l'instance fait échouer."""
    copied: list[str] = []
    size = 0
    missing: list[str] = []
    damaged: list[str] = []
    for sha, expected in manifest["blobs"]:
        target = layout.blob(sha)
        if target.exists() and target.stat().st_size == expected:
            continue
        source = _source_blob(config.files_dir, sha)
        if not source.is_file():
            missing.append(sha)
            continue
        if _copy_hashed(source, target) != sha:
            target.unlink(missing_ok=True)
            damaged.append(sha)
            continue
        copied.append(sha)
        size += expected
    if missing or damaged:
        parts = []
        if missing:
            parts.append(f"{len(missing)} fichier(s) joint(s) absent(s) de l'instance")
        if damaged:
            parts.append(f"{len(damaged)} fichier(s) joint(s) abîmé(s) sur l'instance")
        raise BackupError(", ".join(parts) + f" (par ex. {(missing or damaged)[0]})")
    return copied, size


# --- Preuve ---------------------------------------------------------------------------------


@dataclass(slots=True)
class _Checks:
    items: list[dict[str, Any]]
    errors: list[str]

    def add(self, name: str, ok: bool, detail: str) -> None:
        self.items.append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            self.errors.append(f"{name} : {detail}")


async def verify_backup(config: BackupConfig, name: str) -> dict[str, Any]:
    """Restaure la sauvegarde dans une base jetable et la contrôle ; écrit et renvoie le
    résultat (`ok`, `checks`, `errors`)."""
    layout = Layout(config.root)
    folder = layout.dir(name)
    started = time.monotonic()
    checks = _Checks([], [])
    manifest = read_json(folder / MANIFEST)
    if manifest is None:
        checks.add("manifeste", False, "absent ou illisible")
    else:
        try:
            await _verify(config, layout, folder, manifest, checks)
        except Exception as exc:
            logger.exception("preuve de la sauvegarde %s", name)
            checks.add("restauration", False, str(exc))
    result = {
        "ok": not checks.errors,
        "checked_at": datetime.now(UTC).isoformat(),
        "duration_s": round(time.monotonic() - started, 1),
        "checks": checks.items,
        "errors": checks.errors,
    }
    write_json(folder / VERIFICATION, result)
    logger.info("preuve de la sauvegarde %s : %s", name, "réussie" if result["ok"] else "ÉCHEC")
    return result


async def _verify(
    config: BackupConfig,
    layout: Layout,
    folder: Path,
    manifest: dict[str, Any],
    checks: _Checks,
) -> None:
    dump = folder / DUMP
    if not dump.is_file():
        checks.add("dump", False, "fichier absent")
        return
    digest = await asyncio.to_thread(_sha256, dump)
    checks.add(
        "dump",
        digest == manifest.get("dump_sha256"),
        "empreinte conforme" if digest == manifest.get("dump_sha256") else "empreinte différente",
    )
    if checks.errors:
        return
    await asyncio.to_thread(_check_blobs, layout, manifest, checks)

    scratch = f"trameo_verif_{secrets.token_hex(6)}"
    env, _ = _pg_env(config.dsn)
    admin = await AsyncConnection.connect(config.dsn, autocommit=True)
    try:
        await admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(scratch)))
        try:
            await _run(
                config.pg_restore,
                [
                    "--exit-on-error",
                    "--no-owner",
                    "--no-privileges",
                    f"--dbname={scratch}",
                    str(dump),
                ],
                env,
            )
            checks.add("restauration", True, f"dump restauré dans une base jetable ({scratch})")
            dsn = make_conninfo(config.dsn, dbname=scratch)
            async with await AsyncConnection.connect(dsn) as conn:
                await _check_database(conn, manifest, checks)
        finally:
            await admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(scratch))
            )
    finally:
        await admin.close()


async def _check_database(
    conn: AsyncConnection[Any], manifest: dict[str, Any], checks: _Checks
) -> None:
    schema = None
    if await _scalar(conn, "SELECT to_regclass('public.alembic_version') IS NOT NULL"):
        schema = await _scalar(conn, "SELECT version_num FROM alembic_version")
    checks.add(
        "schéma",
        schema == manifest.get("schema_version"),
        f"version {schema}"
        if schema == manifest.get("schema_version")
        else f"{schema} au lieu de {manifest.get('schema_version')}",
    )
    expected: dict[str, int] = manifest.get("counts") or {}
    counts = await _counts(conn)
    diff = [f"{t} {counts.get(t)} ≠ {n}" for t, n in expected.items() if counts.get(t) != n]
    labels = {"users": "comptes", "workspaces": "espaces", "pages": "pages", "blobs": "fichiers"}
    summary = ", ".join(f"{expected[t]} {label}" for t, label in labels.items() if t in expected)
    checks.add("comptages", not diff, "; ".join(diff) if diff else f"identiques ({summary})")

    cur = await conn.execute(
        "SELECT doc_id FROM doc_updates UNION SELECT doc_id FROM doc_snapshots"
    )
    doc_ids = [str(row[0]) for row in await cur.fetchall()]
    cur = await conn.execute("SELECT id::text FROM pages WHERE kind = 'page'")
    pages = {str(row[0]) for row in await cur.fetchall()}
    roots = [d for d in doc_ids if not _is_uuid(d)]
    others = [d for d in doc_ids if _is_uuid(d)]
    sample = roots + (
        others
        if len(roots) + len(others) <= MAX_DOCS
        else random.sample(others, MAX_DOCS - len(roots))
    )
    broken: list[str] = []
    for doc_id in sample:
        try:
            doc = await _load_doc(conn, doc_id)
            if doc_id in pages:
                fragment_to_json(doc.get("content", type=XmlFragment))
        except Exception as exc:
            broken.append(f"{doc_id} ({exc})")
    checks.add(
        "documents",
        not broken,
        f"{len(sample)} sur {len(doc_ids)} relus"
        if not broken
        else f"{len(broken)} illisibles : {', '.join(broken[:3])}",
    )


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


async def _load_doc(conn: AsyncConnection[Any], doc_id: str) -> Doc[Any]:
    """Comme `DocStore.load` : dernier instantané, puis les mises à jour suivantes."""
    doc: Doc[Any] = Doc()
    cur = await conn.execute(
        "SELECT upto_update_id, state FROM doc_snapshots WHERE doc_id = %s "
        "ORDER BY upto_update_id DESC LIMIT 1",
        (doc_id,),
    )
    row = await cur.fetchone()
    after = 0
    if row is not None:
        after = int(row[0])
        doc.apply_update(bytes(row[1]))
    cur = await conn.execute(
        "SELECT data FROM doc_updates WHERE doc_id = %s AND id > %s ORDER BY id",
        (doc_id, after),
    )
    for (data,) in await cur.fetchall():
        doc.apply_update(bytes(data))
    return doc


def _check_blobs(layout: Layout, manifest: dict[str, Any], checks: _Checks) -> None:
    blobs: list[list[Any]] = manifest.get("blobs") or []
    missing = [
        sha
        for sha, size in blobs
        if not (path := layout.blob(sha)).is_file() or path.stat().st_size != size
    ]
    copied = set(manifest.get("copied") or [])
    older = [sha for sha, _ in blobs if sha not in copied]
    rehash = list(copied) + random.sample(older, min(BLOB_SAMPLE, len(older)))
    damaged = [sha for sha in rehash if sha not in missing and _sha256(layout.blob(sha)) != sha]
    # Un fichier abîmé est retiré : la sauvegarde suivante le recopie depuis l'instance.
    for sha in damaged:
        layout.blob(sha).unlink(missing_ok=True)
    problems = []
    if missing:
        problems.append(f"{len(missing)} absent(s)")
    if damaged:
        problems.append(f"{len(damaged)} abîmé(s), retiré(s) pour être recopié(s)")
    checks.add(
        "fichiers joints",
        not problems,
        ", ".join(problems)
        if problems
        else f"{len(blobs)} présents, {len(rehash)} empreintes recalculées",
    )


# --- Restauration ---------------------------------------------------------------------------


async def restore_backup(config: BackupConfig, name: str) -> dict[str, int]:
    """Remplace la base et complète les fichiers joints de l'instance par la sauvegarde.

    À lancer API et worker arrêtés. Vérifie d'abord le dump et les fichiers attendus."""
    layout = Layout(config.root)
    folder = layout.dir(name)
    manifest = read_json(folder / MANIFEST)
    if manifest is None:
        raise BackupError("manifeste absent ou illisible")
    dump = folder / DUMP
    if not dump.is_file() or await asyncio.to_thread(_sha256, dump) != manifest.get("dump_sha256"):
        raise BackupError("dump absent ou abîmé")
    checks = _Checks([], [])
    await asyncio.to_thread(_check_blobs, layout, manifest, checks)
    if checks.errors:
        raise BackupError("; ".join(checks.errors))

    env, dbname = _pg_env(config.dsn)
    async with await AsyncConnection.connect(config.dsn, autocommit=True) as conn:
        # Un schéma vide : la restauration ne mélange rien avec l'état actuel.
        await conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        await conn.execute("CREATE SCHEMA public")
    await _run(
        config.pg_restore,
        ["--exit-on-error", "--single-transaction", "--no-owner", f"--dbname={dbname}", str(dump)],
        env,
    )
    async with await AsyncConnection.connect(config.dsn, autocommit=True) as conn:
        # A new timeline (ADR 0019): devices holding later copies start over from the server.
        # A backup older than the column gets one from the migration at the next start.
        if await _scalar(
            conn,
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name = 'instance'"
            " AND column_name = 'generation'",
        ):
            await conn.execute("UPDATE instance SET generation = uuidv7()")
    restored = await asyncio.to_thread(_restore_blobs, config, layout, manifest)
    return {"files_restored": restored, "files": len(manifest.get("blobs") or [])}


def _restore_blobs(config: BackupConfig, layout: Layout, manifest: dict[str, Any]) -> int:
    count = 0
    for sha, size in manifest.get("blobs") or []:
        target = _source_blob(config.files_dir, sha)
        if target.is_file() and target.stat().st_size == size:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{sha}.restore")
        shutil.copyfile(layout.blob(sha), tmp)
        os.replace(tmp, target)
        count += 1
    return count


# --- Ménage ---------------------------------------------------------------------------------


def remove_backup(layout: Layout, name: str) -> None:
    shutil.rmtree(layout.dir(name), ignore_errors=True)


def collect_blobs(layout: Layout) -> int:
    """Retire les fichiers joints qu'aucune sauvegarde gardée n'attend plus."""
    wanted: set[str] = set()
    for name in layout.names():
        manifest = read_json(layout.dir(name) / MANIFEST) or {}
        wanted.update(str(sha) for sha, _ in manifest.get("blobs") or [])
    removed = 0
    if not layout.blobs.is_dir():
        return 0
    for path in layout.blobs.glob("*/*/*"):
        if path.is_file() and path.name not in wanted and not path.name.startswith("."):
            with contextlib.suppress(OSError):
                path.unlink()
                removed += 1
    return removed
