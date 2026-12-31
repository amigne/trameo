"""Making a backup, then proving it by restoring it (ADR 0012)."""

import asyncio
import contextlib
import errno
import fcntl
import hashlib
import logging
import os
import random
import secrets
import shlex
import shutil
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pycrdt import Doc, XmlFragment

from trameo import __version__
from trameo.backup.crypto import CryptoError, Sealing
from trameo.backup.layout import (
    DUMP,
    FAILURE,
    MANIFEST,
    VERIFICATION,
    Layout,
    blob_name,
    read_json,
    sealed_dump,
    sealed_key,
    write_json,
)
from trameo.backup.signature import SIGNATURE, Signer
from trameo.blocks import fragment_to_json
from trameo.core.pairs import settled

logger = logging.getLogger(__name__)

FORMAT = 1
# Tables counted at dump time, then in the restored database.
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
    "attachment_history_refs",
    "import_jobs",
)
MAX_DOCS = 1000
# Id prefix of a workspace's root document (`trameo.workspaces.root_doc_id`).
ROOT_PREFIX = "space-"
BLOB_SAMPLE = 50
_CHUNK = 1024 * 1024
# Folder that holds the clear dump of a sealed backup while it is read, and its lock.
_OPEN = ".open-"
_OPEN_LOCK = "lock"
# Clear files without a lock are left alone for this long: they may still be in use.
_LEFT_OVER_SECONDS = 3600.0


class BackupError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class BackupConfig:
    dsn: str
    """psycopg connection to the instance's database (`postgresql://…`)."""
    root: Path
    files_dir: Path
    pg_dump: str = "pg_dump"
    pg_restore: str = "pg_restore"
    sealer: Sealing | None = None
    """Encryption at rest (#295, #590): age, or the former format; None: clear backups."""
    readers: tuple[Sealing, ...] = ()
    """Other keys, only to read back older backups (former format, #590)."""

    signer: Signer | None = None
    """Signs the backups, and tells those of this instance (ADR 0062); None: unsigned."""

    def key(self, key_id: str | None) -> Sealing | None:
        """The key a backup is sealed with, among those the instance holds."""
        for sealing in (self.sealer, *self.readers):
            if sealing is not None and sealing.key_id == key_id:
                return sealing
        return None


# --- Tools ----------------------------------------------------------------------------------


def _pg_env(dsn: str) -> tuple[dict[str, str], str]:
    """`PG*` variables for the PostgreSQL tools (the password out of the command line,
    invisible in `ps`), and the database name."""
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
        raise BackupError(f"{Path(shlex.split(command)[0]).name} failed: {' / '.join(detail)}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_hashed(source: Path, target: Path) -> str:
    """Copies `source` to `target` (through a temporary file) and returns its digest."""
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


# --- Backup ---------------------------------------------------------------------------------


async def create_backup(config: BackupConfig, kind: str, now: datetime | None = None) -> str:
    """Writes a full backup and returns its name. On failure, the folder keeps a
    `failure.json` and the error is raised."""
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
        _write_manifest(config, folder, manifest, signed=True)
    except Exception as exc:
        if config.sealer is not None:
            # Nothing stays in clear.
            (folder / DUMP).unlink(missing_ok=True)
        write_json(
            folder / FAILURE,
            {"kind": kind, "error": str(exc), "failed_at": datetime.now(UTC).isoformat()},
        )
        raise
    logger.info(
        "backup %s written: %s bytes of dump, %d files copied",
        folder.name,
        manifest["dump_size"],
        len(copied),
    )
    return folder.name


def _write_manifest(
    config: BackupConfig, folder: Path, manifest: dict[str, Any], *, signed: bool
) -> None:
    """Writes the manifest, signed when asked and when the instance has a key for it."""
    if signed and config.signer is not None:
        manifest = config.signer.sign(manifest, folder.name)
    write_json(folder / MANIFEST, manifest)


async def _dump(config: BackupConfig, folder: Path, created: datetime) -> dict[str, Any]:
    env, dbname = _pg_env(config.dsn)
    target = folder / DUMP
    async with await AsyncConnection.connect(config.dsn) as conn, conn.transaction():
        # A single snapshot: counts, expected files and dump see the same state.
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
    sealer = config.sealer
    return {
        "format": FORMAT,
        "name": folder.name,
        # The dump stays in clear until the proof, then is sealed (`seal_dump`).
        **({"sealed": {"mode": sealer.mode_name, "key_id": sealer.key_id}} if sealer else {}),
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
    """Copies the attached files the backups folder does not have yet. The digest is
    checked during the copy: a damaged file on the instance makes it fail."""
    copied: list[str] = []
    size = 0
    missing: list[str] = []
    damaged: list[str] = []
    sealer = config.sealer
    key_id = sealer.key_id if sealer else None
    for sha, expected in manifest["blobs"]:
        target = layout.blob(sha, key_id)
        stored = sealer.sealed_size(expected) if sealer else expected
        if target.exists() and target.stat().st_size == stored:
            continue
        source = _source_blob(config.files_dir, sha)
        if not source.is_file():
            missing.append(sha)
            continue
        digest = sealer.seal_file(source, target) if sealer else _copy_hashed(source, target)
        if digest != sha:
            target.unlink(missing_ok=True)
            damaged.append(sha)
            continue
        copied.append(sha)
        size += expected
    if missing or damaged:
        parts = []
        if missing:
            parts.append(f"{len(missing)} attached file(s) missing from the instance")
        if damaged:
            parts.append(f"{len(damaged)} attached file(s) damaged on the instance")
        raise BackupError(", ".join(parts) + f" (e.g. {(missing or damaged)[0]})")
    return copied, size


# --- Proof ----------------------------------------------------------------------------------


@dataclass(slots=True)
class _Checks:
    items: list[dict[str, Any]]
    errors: list[str]

    def add(self, name: str, ok: bool, detail: str) -> None:
        self.items.append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            self.errors.append(f"{name} : {detail}")


async def verify_backup(
    config: BackupConfig,
    name: str,
    *,
    allow_clear: bool = False,
    allow_unsigned: bool = False,
    every_file: bool = False,
) -> dict[str, Any]:
    """Restores the backup into a throwaway database and checks it; writes and returns the
    result (`ok`, `checks`, `errors`). `allow_clear`: see `_refuse_clear`; `allow_unsigned`:
    see `_refuse_unsigned`; `every_file`: computes the digest of every attached file again,
    not only of a sample."""
    layout = Layout(config.root)
    folder = layout.dir(name)
    started = time.monotonic()
    checks = _Checks([], [])
    manifest = read_json(folder / MANIFEST)
    if manifest is not None and not allow_unsigned:
        _refuse_unsigned(config, folder, manifest)
    if manifest is not None and not allow_clear:
        _refuse_clear(config, folder, manifest)
    if manifest is None:
        checks.add("manifest", False, "missing or unreadable")
    else:
        try:
            await _verify(config, layout, folder, manifest, checks, every_file)
        except Exception as exc:
            logger.exception("proof of backup %s", name)
            checks.add("restore", False, str(exc))
        if sealed_key(manifest) is not None and (folder / DUMP).is_file():
            try:
                await asyncio.to_thread(_seal_dump, config, folder, manifest)
                checks.add("sealing", True, "dump sealed, clear copy removed")
            except Exception as exc:
                logger.exception("sealing of backup %s", name)
                checks.add("sealing", False, str(exc))
    result = {
        "ok": not checks.errors,
        "checked_at": datetime.now(UTC).isoformat(),
        "duration_s": round(time.monotonic() - started, 1),
        "checks": checks.items,
        "errors": checks.errors,
    }
    write_json(folder / VERIFICATION, result)
    logger.info("proof of backup %s: %s", name, "passed" if result["ok"] else "FAILED")
    return result


def _in_clear(folder: Path, manifest: dict[str, Any]) -> bool:
    """Whether the dump that would be read is a clear one, whatever the manifest says."""
    return sealed_key(manifest) is None or (
        (folder / DUMP).is_file() and not _sealed(folder, manifest)
    )


def _refuse_clear(config: BackupConfig, folder: Path, manifest: dict[str, Any]) -> None:
    """An instance that seals its backups does not run a clear dump found among them."""
    if config.sealer is not None and _in_clear(folder, manifest):
        raise BackupError(
            "this backup is not encrypted, while this instance encrypts its backups: make sure"
            " that it is yours (made before the encryption was set, for example), then run"
            " again with --allow-clear"
        )


def _refuse_unsigned(config: BackupConfig, folder: Path, manifest: dict[str, Any]) -> None:
    """Reading a backup back runs what it contains, with the rights of the instance on
    PostgreSQL: one whose origin is not known is only read when asked."""
    if config.signer is not None:
        problem = config.signer.problem(manifest, folder.name)
    elif SIGNATURE in manifest:
        problem = (
            "this backup is signed, and this instance does not have the key to check it"
            " (TRAMEO_BACKUP_SIGNING_KEY)"
        )
    else:
        return
    if problem is not None:
        raise BackupError(
            f"{problem}. Make sure that it is yours and that nobody changed it, then run again"
            " with --allow-unsigned"
        )


def forget_interrupted(config: BackupConfig, names: Iterable[str]) -> None:
    """Removes the clear dumps of backups interrupted before their proof, once a later one
    is proved. They are never sealed afterwards: anyone may have put them there."""
    for name in names:
        with contextlib.suppress(OSError):
            (Layout(config.root).dir(name) / DUMP).unlink(missing_ok=True)


def _seal_dump(config: BackupConfig, folder: Path, manifest: dict[str, Any]) -> None:
    """Seals the clear dump of a backup, then removes it (#295)."""
    sealer = config.sealer
    clear = folder / DUMP
    if _sealed(folder, manifest):
        # Done before: only the clear copy was left.
        clear.unlink(missing_ok=True)
        return
    if sealer is None or sealer.key_id != sealed_key(manifest):
        clear.unlink(missing_ok=True)
        raise BackupError("the key changed while the backup was made: clear dump removed")
    target = folder / sealed_dump(manifest)
    # A backup accepted without a signature does not get one.
    signed = config.signer is not None and config.signer.problem(manifest, folder.name) is None
    try:
        if sealer.seal_file(clear, target) != manifest.get("dump_sha256"):
            target.unlink(missing_ok=True)
            raise BackupError("dump changed while it was sealed")
        manifest["dump_sealed_sha256"] = _sha256(target)
        manifest["dump_sealed_size"] = target.stat().st_size
        # Before the clear dump goes: a process stopped in between seals it again.
        _write_manifest(config, folder, manifest, signed=signed)
    finally:
        clear.unlink(missing_ok=True)


def _holder(config: BackupConfig, manifest: dict[str, Any]) -> Sealing:
    """The key a sealed backup is sealed with. Raises `BackupError` when the instance does
    not hold it."""
    key_id = sealed_key(manifest)
    sealing = config.key(key_id)
    if sealing is None:
        held = [s.key_id for s in (config.sealer, *config.readers) if s is not None]
        raise BackupError(
            f"sealed with the key {key_id}; this instance "
            + (f"holds the key(s) {', '.join(held)}" if held else "has no backup key")
        )
    return sealing


def _opener(config: BackupConfig, manifest: dict[str, Any]) -> Sealing | None:
    """The key that reads back a sealed backup, or None when this instance cannot.
    Raises `BackupError` when the instance does not hold its key."""
    sealing = _holder(config, manifest)
    return sealing if sealing.can_open else None


@contextlib.contextmanager
def _clear_dump(
    config: BackupConfig, folder: Path, manifest: dict[str, Any]
) -> Iterator[Path | None]:
    """The clear dump of a backup, opened into a temporary file when it is sealed; None
    when the instance cannot read it back (public key without the private key)."""
    clear = folder / DUMP
    if _in_clear(folder, manifest):
        yield clear
        return
    sealer = _opener(config, manifest)
    if sealer is None:
        yield None
        return
    place = folder / f"{_OPEN}{secrets.token_hex(4)}"
    place.mkdir(mode=0o700)
    tmp = place / DUMP
    # Locked while it is in use: the lock goes with the process, even killed.
    lock = (place / _OPEN_LOCK).open("wb")
    try:
        with contextlib.suppress(OSError):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            digest = sealer.open_file(folder / sealed_dump(manifest), tmp)
        except CryptoError as exc:
            raise BackupError(f"sealed dump: {exc}") from None
        if digest != manifest.get("dump_sha256"):
            raise BackupError("sealed dump: digest differs")
        yield tmp
    finally:
        shutil.rmtree(place, ignore_errors=True)
        lock.close()


def never_sealed(config: BackupConfig) -> list[str]:
    """Backups to seal whose dump is still in clear, interrupted before their proof: see
    `forget_interrupted`."""
    layout = Layout(config.root)
    found = []
    for name in layout.names():
        folder = layout.dir(name)
        manifest = read_json(folder / MANIFEST)
        with contextlib.suppress(OSError):
            if (
                manifest is not None
                and sealed_key(manifest) is not None
                and (folder / DUMP).is_file()
                and not _sealed(folder, manifest)
                and _old(folder / DUMP)
            ):
                found.append(name)
    return found


def _sealed(folder: Path, manifest: dict[str, Any]) -> bool:
    """Whether the dump was sealed to the end: the manifest then holds its digest."""
    return (
        manifest.get("dump_sealed_sha256") is not None
        and (folder / sealed_dump(manifest)).is_file()
    )


def _old(path: Path) -> bool:
    return time.time() - path.stat().st_mtime > _LEFT_OVER_SECONDS


def _abandoned(place: Path) -> bool:
    """Whether the process that opened a dump there is gone."""
    try:
        with (place / _OPEN_LOCK).open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except FileNotFoundError:
        return _old(place)
    except OSError:
        return False


def remove_clear_leftovers(config: BackupConfig, *, alone: bool = False) -> int:
    """Removes the clear dumps that a process killed in the middle of its work left next to
    sealed backups. Returns how many. `alone`: the caller holds the lock of the backups;
    otherwise one may be in progress, whose dump waits in clear for its files."""
    layout = Layout(config.root)
    removed = 0
    for name in layout.names():
        folder = layout.dir(name)
        try:
            for place in folder.glob(f"{_OPEN}*"):
                if _abandoned(place):
                    shutil.rmtree(place, ignore_errors=True)
                    removed += 1
            # As versions before 0.4.3 named them.
            for path in folder.glob(f".{DUMP}.*.open*"):
                if _old(path):
                    path.unlink(missing_ok=True)
                    removed += 1
            clear = folder / DUMP
            manifest = read_json(folder / MANIFEST)
            if manifest is None and not alone and layout.running() is not None:
                continue
            sealed = config.sealer is not None if manifest is None else sealed_key(manifest)
            # Stopped before its dump was sealed. When it only misses its proof, see
            # `never_sealed`.
            finished = manifest is None or _sealed(folder, manifest)
            if sealed and finished and clear.is_file() and _old(clear):
                clear.unlink(missing_ok=True)
                removed += 1
        except OSError, RuntimeError:
            logger.exception("clear files of backup %s", name)
    if removed:
        logger.warning("backups: %d clear dumps left by an interrupted run removed", removed)
    return removed


async def _verify(
    config: BackupConfig,
    layout: Layout,
    folder: Path,
    manifest: dict[str, Any],
    checks: _Checks,
    every: bool,
) -> None:
    sealed = sealed_key(manifest) is not None

    async def check_blobs(opener: Sealing | None = None, holder: Sealing | None = None) -> None:
        await asyncio.to_thread(
            _check_blobs, config, layout, manifest, checks, opener, holder, every=every
        )

    if not _in_clear(folder, manifest):
        # An older backup: the sealed file is checked first, then opened when possible.
        target = folder / sealed_dump(manifest)
        if not target.is_file():
            checks.add("dump", False, "sealed file missing")
            return
        digest = await asyncio.to_thread(_sha256, target)
        same = digest == manifest.get("dump_sealed_sha256")
        checks.add("dump", same, "sealed, digest matches" if same else "sealed, digest differs")
        if not same:
            return
        try:
            holder = _holder(config, manifest)
        except BackupError as exc:
            checks.add("key", False, str(exc))
            return
        opener = holder if holder.can_open else None
        await check_blobs(opener, holder)
        if opener is None:
            checks.add(
                "restore",
                True,
                "not run again: the key that reads this backup back is not given",
            )
            return
    else:
        dump = folder / DUMP
        if not dump.is_file():
            checks.add("dump", False, "file missing")
            return
        digest = await asyncio.to_thread(_sha256, dump)
        checks.add(
            "dump",
            digest == manifest.get("dump_sha256"),
            "digest matches" if digest == manifest.get("dump_sha256") else "digest differs",
        )
        if checks.errors:
            return
        if sealed:
            try:
                holder = _holder(config, manifest)
            except BackupError as exc:
                checks.add("key", False, str(exc))
                return
            opener = holder if holder.can_open else None
            await check_blobs(opener, holder)
        else:
            await check_blobs()
    with _clear_dump(config, folder, manifest) as clear:
        if clear is None:
            checks.add("restore", False, "the dump cannot be read back")
            return
        await _prove(config, clear, manifest, checks)


async def _prove(
    config: BackupConfig, dump: Path, manifest: dict[str, Any], checks: _Checks
) -> None:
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
            checks.add("restore", True, f"dump restored into a throwaway database ({scratch})")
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
        "schema",
        schema == manifest.get("schema_version"),
        f"version {schema}"
        if schema == manifest.get("schema_version")
        else f"{schema} instead of {manifest.get('schema_version')}",
    )
    expected: dict[str, int] = manifest.get("counts") or {}
    counts = await _counts(conn)
    diff = [f"{t} {counts.get(t)} ≠ {n}" for t, n in expected.items() if counts.get(t) != n]
    labels = {"users": "accounts", "workspaces": "workspaces", "pages": "pages", "blobs": "files"}
    summary = ", ".join(f"{expected[t]} {label}" for t, label in labels.items() if t in expected)
    checks.add("counts", not diff, "; ".join(diff) if diff else f"identical ({summary})")

    cur = await conn.execute(
        "SELECT doc_id FROM doc_updates UNION SELECT doc_id FROM doc_snapshots"
    )
    doc_ids = [str(row[0]) for row in await cur.fetchall()]
    cur = await conn.execute("SELECT id::text FROM pages WHERE kind = 'page'")
    pages = {str(row[0]) for row in await cur.fetchall()}
    # The root documents (`space-<id>`) are all read again; pages, comments (ADR 0031) and
    # the other documents by sample.
    roots = [d for d in doc_ids if d.startswith(ROOT_PREFIX)]
    others = [d for d in doc_ids if not d.startswith(ROOT_PREFIX)]
    sample = roots + (
        others
        if len(roots) + len(others) <= MAX_DOCS
        else random.sample(others, max(0, MAX_DOCS - len(roots)))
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
        f"{len(sample)} of {len(doc_ids)} read again"
        if not broken
        else f"{len(broken)} unreadable: {', '.join(broken[:3])}",
    )


async def _load_doc(conn: AsyncConnection[Any], doc_id: str) -> Doc[Any]:
    """Like `DocStore.load`: the latest snapshot, then the following updates."""
    parts: list[bytes] = []
    cur = await conn.execute(
        "SELECT upto_update_id, state FROM doc_snapshots WHERE doc_id = %s "
        "ORDER BY upto_update_id DESC LIMIT 1",
        (doc_id,),
    )
    row = await cur.fetchone()
    after = 0
    if row is not None:
        after = int(row[0])
        parts.append(bytes(row[1]))
    cur = await conn.execute(
        "SELECT data FROM doc_updates WHERE doc_id = %s AND id > %s ORDER BY id",
        (doc_id, after),
    )
    parts += [bytes(data) for (data,) in await cur.fetchall()]
    doc: Doc[Any] = Doc()
    for part in settled(parts)[0]:
        doc.apply_update(part)
    return doc


def _sealed_digest(sealer: Sealing, path: Path) -> str | None:
    try:
        return sealer.open_file(path, None)
    except CryptoError:
        return None


def _faulty_blobs(
    layout: Layout,
    manifest: dict[str, Any],
    opener: Sealing | None,
    holder: Sealing | None,
    *,
    every: bool,
) -> tuple[list[str], list[str], int]:
    """The attached files of a backup that are missing, those that are damaged, and how many
    digests were computed again: all of them (`every`), or the ones the backup copied and a
    sample of the others. A sealed backup read without the key that opens it only checks the
    sizes: its files were checked when they were sealed."""
    blobs: list[list[Any]] = manifest.get("blobs") or []
    key_id = sealed_key(manifest)
    sizes = holder or opener

    def stored(size: int) -> int:
        return size if key_id is None or sizes is None else sizes.sealed_size(size)

    missing = [
        sha
        for sha, size in blobs
        if not (path := layout.blob(sha, key_id)).is_file() or path.stat().st_size != stored(size)
    ]
    copied = set(manifest.get("copied") or [])
    older = [sha for sha, _ in blobs if sha not in copied]
    if key_id is not None and opener is None:
        rehash: list[str] = []
    elif every:
        rehash = [sha for sha, _ in blobs]
    else:
        rehash = list(copied) + random.sample(older, min(BLOB_SAMPLE, len(older)))

    def digest(sha: str) -> str | None:
        path = layout.blob(sha, key_id)
        try:
            return _sha256(path) if opener is None else _sealed_digest(opener, path)
        except OSError as exc:
            # A failing disk. Any other error, such as too many open files, may pass: it says
            # nothing about the file.
            if exc.errno != errno.EIO:
                raise OSError(exc.errno, exc.strerror, sha) from exc
            logger.warning("backup: attached file %s cannot be read: %s", sha, exc)
            return None

    absent = set(missing)
    damaged = [sha for sha in rehash if sha not in absent and digest(sha) != sha]
    return missing, damaged, len(rehash)


def _check_blobs(
    config: BackupConfig,
    layout: Layout,
    manifest: dict[str, Any],
    checks: _Checks,
    opener: Sealing | None = None,
    holder: Sealing | None = None,
    *,
    every: bool,
) -> None:
    """The proof of the attached files: see `_faulty_blobs`."""
    missing, damaged, rehashed = _faulty_blobs(layout, manifest, opener, holder, every=every)
    problems = []
    if missing:
        problems.append(f"{len(missing)} missing")
    # A damaged file is removed when the instance has it intact: the next backup copies it
    # again. Otherwise it stays: this backup may hold its only copy (#959).
    sizes = dict(manifest.get("blobs") or [])
    again = []
    for sha in damaged:
        if _holds(_source_blob(config.files_dir, sha), sha, sizes[sha]):
            with contextlib.suppress(OSError):
                layout.blob(sha, sealed_key(manifest)).unlink(missing_ok=True)
                again.append(sha)
    if again:
        problems.append(f"{len(again)} damaged, removed to be copied again")
    if len(damaged) > len(again):
        problems.append(f"{len(damaged) - len(again)} damaged")
    checks.add(
        "attached files",
        not problems,
        ", ".join(problems)
        if problems
        else f"{len(manifest.get('blobs') or [])} present, {rehashed} digests computed again",
    )


# --- Restore -----------------------------------------------------------------------------


async def restore_backup(
    config: BackupConfig,
    name: str,
    *,
    allow_clear: bool = False,
    allow_unsigned: bool = False,
    skip_faulty_files: bool = False,
) -> dict[str, int]:
    """Replaces the database and completes the instance's attached files from the backup.
    `allow_clear`: see `_refuse_clear`; `allow_unsigned`: see `_refuse_unsigned`;
    `skip_faulty_files`: restores the rest when attached files are missing or damaged.

    To run with the API and the worker stopped. Checks the dump and every attached file
    first, and changes nothing in the backup."""
    layout = Layout(config.root)
    folder = layout.dir(name)
    manifest = read_json(folder / MANIFEST)
    if manifest is None:
        raise BackupError("manifest missing or unreadable")
    if not allow_unsigned:
        _refuse_unsigned(config, folder, manifest)
    if not allow_clear:
        _refuse_clear(config, folder, manifest)
    opener: Sealing | None = None
    if sealed_key(manifest) is not None:
        opener = _opener(config, manifest)
        if opener is None:
            raise BackupError(
                "the key that reads this backup back is needed: TRAMEO_BACKUP_IDENTITY"
                " (age), or TRAMEO_BACKUP_PRIVATE_KEY (former format)"
            )
    try:
        missing, damaged, _ = await asyncio.to_thread(
            _faulty_blobs, layout, manifest, opener, opener, every=True
        )
    except OSError as exc:
        # Some disks report a damaged file with another error than EIO (#1005).
        raise BackupError(
            f"attached file {exc.filename} cannot be read: {exc.strerror}. Nothing was changed"
        ) from exc
    for kind, found in (("missing", missing), ("damaged", damaged)):
        for sha in found:
            logger.warning("restore: attached file %s is %s in the backup", sha, kind)
    if (missing or damaged) and not skip_faulty_files:
        raise BackupError(
            f"attached files: {len(missing)} missing, {len(damaged)} damaged (e.g. "
            f"{(missing or damaged)[0]}). Nothing was changed. Another copy of the backup may"
            " have them; add --skip-faulty-files to restore everything else"
        )
    with _clear_dump(config, folder, manifest) as dump:
        if (
            dump is None
            or not dump.is_file()
            or await asyncio.to_thread(_sha256, dump) != manifest.get("dump_sha256")
        ):
            raise BackupError("dump missing or damaged")
        await _restore_dump(config, dump)
    restored, left = await asyncio.to_thread(
        _restore_blobs, config, layout, manifest, opener, {*missing, *damaged}
    )
    return {
        "files_restored": restored,
        "files": len(manifest.get("blobs") or []),
        "files_skipped": left,
    }


async def _restore_dump(config: BackupConfig, dump: Path) -> None:
    env, dbname = _pg_env(config.dsn)
    async with await AsyncConnection.connect(config.dsn, autocommit=True) as conn:
        # An empty schema: the restore mixes nothing with the current state.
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


def _holds(path: Path, sha: str, size: int) -> bool:
    """Whether the instance has this attached file, readable and intact."""
    try:
        return path.is_file() and path.stat().st_size == size and _sha256(path) == sha
    except OSError:
        return False


def _restore_blobs(
    config: BackupConfig,
    layout: Layout,
    manifest: dict[str, Any],
    opener: Sealing | None,
    faulty: set[str],
) -> tuple[int, int]:
    """Copies back the attached files that the instance lacks or holds damaged, except the
    faulty ones of the backup. Returns how many were copied, and how many the instance is
    left without."""
    copied = left = 0
    key_id = sealed_key(manifest)
    for sha, size in manifest.get("blobs") or []:
        target = _source_blob(config.files_dir, sha)
        if _holds(target, sha, size):
            continue
        if sha in faulty:
            left += 1
            continue
        # The database is already replaced: a file that fails only now does not keep the
        # following ones from being copied.
        source = layout.blob(sha, key_id)
        fresh = target.with_name(f".{sha}.restore")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = opener.open_file(source, fresh) if opener else _copy_hashed(source, fresh)
            if digest != sha:
                raise BackupError("digest differs")
            os.replace(fresh, target)
        except (BackupError, CryptoError, OSError) as exc:
            logger.warning("restore: attached file %s not copied back: %s", sha, exc)
            left += 1
            continue
        finally:
            with contextlib.suppress(OSError):
                fresh.unlink(missing_ok=True)
        copied += 1
    return copied, left


# --- Cleanup ---------------------------------------------------------------------------------


def remove_backup(layout: Layout, name: str) -> None:
    shutil.rmtree(layout.dir(name), ignore_errors=True)


def collect_blobs(layout: Layout) -> int:
    """Removes the attached files that no kept backup expects any more."""
    wanted: set[str] = set()
    for name in layout.names():
        manifest = read_json(layout.dir(name) / MANIFEST) or {}
        key_id = sealed_key(manifest)
        wanted.update(blob_name(str(sha), key_id) for sha, _ in manifest.get("blobs") or [])
    removed = 0
    if not layout.blobs.is_dir():
        return 0
    for path in layout.blobs.glob("*/*/*"):
        if path.is_file() and path.name not in wanted and not path.name.startswith("."):
            with contextlib.suppress(OSError):
                path.unlink()
                removed += 1
    return removed
