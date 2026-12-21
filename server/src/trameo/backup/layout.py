"""Layout of the backups on disk (ADR 0012).

Files are the reference: the history is read from the folders, not from the database, so
that a restore does not "forget" the backups made since.

    backups/
      blobs/sha256/ab/cd/<digest>      attached files, shared
      blobs/sha256/ab/cd/<digest>.<key id>  the same, sealed (#295; an age file, #590)
      <name>/db.dump                   pg_dump in custom format
      <name>/db.dump.age               the same, sealed with age (#590): the clear one is
                                       removed once the backup is proved
      <name>/db.dump.sealed            the same, sealed in the former format (#295)
      <name>/manifest.json             what the backup holds
      <name>/verification.json         result of the proof
      <name>/failure.json              error, if the backup failed
      .running                         backup in progress (lock)
      state.json                       last alert sent
"""

import contextlib
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

NAME_FORMAT = "%Y-%m-%dT%H%M%SZ"
_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{6}Z(?:-\d+)?$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
DUMP = "db.dump"
SEALED_DUMP = "db.dump.sealed"
AGE_DUMP = "db.dump.age"
_KEY_ID = re.compile(r"^[0-9a-f]{16}$")
MANIFEST = "manifest.json"
VERIFICATION = "verification.json"
FAILURE = "failure.json"
# A lock older than this comes from a worker stopped in the middle of a backup.
STALE_LOCK_SECONDS = 6 * 3600

Status = Literal["ok", "failed", "running", "unverified"]


def blob_name(sha256: str, key_id: str | None) -> str:
    return sha256 if key_id is None else f"{sha256}.{key_id}"


def sealed_key(manifest: dict[str, Any]) -> str | None:
    """Id of the key a backup is sealed with, or None for a clear backup (#295)."""
    sealed = manifest.get("sealed")
    key_id = sealed.get("key_id") if isinstance(sealed, dict) else None
    return key_id if isinstance(key_id, str) and _KEY_ID.match(key_id) else None


def sealed_mode(manifest: dict[str, Any]) -> str | None:
    """How a backup is sealed: `age`, `secret` or `public` (former format), or None."""
    sealed = manifest.get("sealed")
    mode = sealed.get("mode") if isinstance(sealed, dict) else None
    return mode if isinstance(mode, str) and sealed_key(manifest) is not None else None


def sealed_dump(manifest: dict[str, Any]) -> str:
    """Name of the sealed dump of a backup."""
    return AGE_DUMP if sealed_mode(manifest) == "age" else SEALED_DUMP


def valid_name(name: str) -> bool:
    return bool(_NAME.match(name))


def write_json(path: Path, value: Any) -> None:
    """Writes to a temporary file first: a JSON file is never half written."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", "utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text("utf-8"))
    except OSError, ValueError:
        return None
    return value if isinstance(value, dict) else None


@dataclass(frozen=True, slots=True)
class BackupInfo:
    """Summary of a backup, for the list and the interface."""

    name: str
    kind: str
    created_at: str
    status: Status
    size: int
    """Dump and attached files copied by this backup, in bytes."""
    counts: dict[str, int]
    files: int
    verified_at: str | None
    error: str | None
    checks: list[dict[str, Any]]


class Layout:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.blobs = root / "blobs" / "sha256"

    def blob(self, sha256: str, key_id: str | None = None) -> Path:
        """An attached file, clear or sealed with the key `key_id` (#295)."""
        if not _SHA256.match(sha256):
            raise ValueError("invalid digest")
        if key_id is not None and not _KEY_ID.match(key_id):
            raise ValueError("invalid key id")
        return self.blobs / sha256[:2] / sha256[2:4] / blob_name(sha256, key_id)

    def dir(self, name: str) -> Path:
        if not valid_name(name):
            raise ValueError(f"invalid backup name: {name}")
        return self.root / name

    def new_dir(self, now: datetime) -> Path:
        base = now.astimezone(UTC).strftime(NAME_FORMAT)
        for n in range(100):
            path = self.root / (base if n == 0 else f"{base}-{n}")
            try:
                path.mkdir(parents=True)
            except FileExistsError:
                continue
            return path
        raise RuntimeError("cannot create the backup folder")

    def names(self) -> list[str]:
        """Backups, newest first."""
        if not self.root.is_dir():
            return []
        found = [p.name for p in self.root.iterdir() if p.is_dir() and valid_name(p.name)]
        return sorted(found, reverse=True)

    # --- Lock ---------------------------------------------------------------------------

    @property
    def _lock(self) -> Path:
        return self.root / ".running"

    def running(self) -> dict[str, Any] | None:
        lock = read_json(self._lock)
        if lock is None:
            return None
        if time.time() - float(lock.get("since", 0)) > STALE_LOCK_SECONDS:
            return None
        return lock

    def acquire(self, name: str) -> bool:
        """Takes the lock; false if another backup is already running."""
        self.root.mkdir(parents=True, exist_ok=True)
        if self._lock.exists() and self.running() is None:
            self._lock.unlink(missing_ok=True)
        try:
            fd = os.open(self._lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o640)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"name": name, "since": time.time(), "pid": os.getpid()}, out)
        return True

    def relabel(self, name: str) -> None:
        """Gives the lock the backup's name, once its folder is created."""
        lock = read_json(self._lock)
        if lock is not None:
            write_json(self._lock, {**lock, "name": name})

    def release(self) -> None:
        with contextlib.suppress(OSError):
            self._lock.unlink()

    # --- Reading ------------------------------------------------------------------------

    def info(self, name: str) -> BackupInfo:
        folder = self.dir(name)
        manifest = read_json(folder / MANIFEST) or {}
        verification = read_json(folder / VERIFICATION)
        failure = read_json(folder / FAILURE)
        lock = self.running()
        status: Status
        error: str | None = None
        if failure is not None:
            status, error = "failed", str(failure.get("error") or "failed")
        elif verification is not None:
            status = "ok" if verification.get("ok") else "failed"
            if not verification.get("ok"):
                errors = verification.get("errors") or ["proof failed"]
                error = "; ".join(str(e) for e in errors[:3])
        elif lock is not None and lock.get("name") == name:
            status = "running"
        else:
            status = "unverified"
        size = int(manifest.get("dump_size") or 0) + int(manifest.get("copied_size") or 0)
        created = manifest.get("created_at")
        if not isinstance(created, str):
            created = datetime.strptime(name[:18], NAME_FORMAT).replace(tzinfo=UTC).isoformat()
        counts = manifest.get("counts")
        return BackupInfo(
            name=name,
            kind=str(manifest.get("kind") or (failure or {}).get("kind") or "scheduled"),
            created_at=created,
            status=status,
            size=size,
            counts=counts if isinstance(counts, dict) else {},
            files=len(manifest.get("blobs") or []),
            verified_at=(verification or {}).get("checked_at"),
            error=error,
            checks=list((verification or {}).get("checks") or []),
        )

    def all(self) -> list[BackupInfo]:
        return [self.info(name) for name in self.names()]
