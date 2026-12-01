"""Rangement des sauvegardes sur le disque (ADR 0012).

Les fichiers font foi : l'historique se lit dans les dossiers, pas dans la base, pour qu'une
restauration ne fasse pas « oublier » les sauvegardes faites depuis.

    backups/
      blobs/sha256/ab/cd/<empreinte>   fichiers joints, partagés
      <nom>/db.dump                    pg_dump au format custom
      <nom>/manifest.json              ce que contient la sauvegarde
      <nom>/verification.json          résultat de la preuve
      <nom>/failure.json               erreur, si la sauvegarde a échoué
      .running                         sauvegarde en cours (verrou)
      state.json                       dernière alerte envoyée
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
MANIFEST = "manifest.json"
VERIFICATION = "verification.json"
FAILURE = "failure.json"
# Un verrou plus vieux que ça vient d'un worker arrêté en pleine sauvegarde.
STALE_LOCK_SECONDS = 6 * 3600

Status = Literal["ok", "failed", "running", "unverified"]


def valid_name(name: str) -> bool:
    return bool(_NAME.match(name))


def write_json(path: Path, value: Any) -> None:
    """Écrit d'abord dans un fichier temporaire : un fichier JSON n'est jamais à moitié écrit."""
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
    """Résumé d'une sauvegarde, pour la liste et l'interface."""

    name: str
    kind: str
    created_at: str
    status: Status
    size: int
    """Dump et fichiers joints copiés par cette sauvegarde, en octets."""
    counts: dict[str, int]
    files: int
    verified_at: str | None
    error: str | None
    checks: list[dict[str, Any]]


class Layout:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.blobs = root / "blobs" / "sha256"

    def blob(self, sha256: str) -> Path:
        if not _SHA256.match(sha256):
            raise ValueError("empreinte invalide")
        return self.blobs / sha256[:2] / sha256[2:4] / sha256

    def dir(self, name: str) -> Path:
        if not valid_name(name):
            raise ValueError(f"nom de sauvegarde invalide : {name}")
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
        raise RuntimeError("impossible de créer le dossier de la sauvegarde")

    def names(self) -> list[str]:
        """Sauvegardes, la plus récente d'abord."""
        if not self.root.is_dir():
            return []
        found = [p.name for p in self.root.iterdir() if p.is_dir() and valid_name(p.name)]
        return sorted(found, reverse=True)

    # --- Verrou -------------------------------------------------------------------------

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
        """Prend le verrou ; faux si une autre sauvegarde tourne déjà."""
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
        """Donne au verrou le nom de la sauvegarde, une fois son dossier créé."""
        lock = read_json(self._lock)
        if lock is not None:
            write_json(self._lock, {**lock, "name": name})

    def release(self) -> None:
        with contextlib.suppress(OSError):
            self._lock.unlink()

    # --- Lecture ------------------------------------------------------------------------

    def info(self, name: str) -> BackupInfo:
        folder = self.dir(name)
        manifest = read_json(folder / MANIFEST) or {}
        verification = read_json(folder / VERIFICATION)
        failure = read_json(folder / FAILURE)
        lock = self.running()
        status: Status
        error: str | None = None
        if failure is not None:
            status, error = "failed", str(failure.get("error") or "échec")
        elif verification is not None:
            status = "ok" if verification.get("ok") else "failed"
            if not verification.get("ok"):
                errors = verification.get("errors") or ["preuve échouée"]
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
