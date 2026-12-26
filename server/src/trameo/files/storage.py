"""Storage of file contents, stored by SHA-256 digest.

The `FileStorage` interface will allow adding S3 storage; V1 writes to disk.
"""

import hashlib
import os
import re
import tempfile
import time
from collections.abc import AsyncIterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from trameo.core.disk import Room

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
CHUNK = 1024 * 1024


class TooLarge(Exception):
    """The content exceeds the maximum allowed size."""


@dataclass(frozen=True, slots=True)
class Staged:
    """Content received in a temporary file, before being put in its place."""

    path: Path
    sha256: str
    size: int

    def discard(self) -> None:
        self.path.unlink(missing_ok=True)


class FileStorage(Protocol):
    async def stage(self, chunks: AsyncIterable[bytes], max_size: int) -> Staged: ...
    def commit(self, staged: Staged) -> None: ...
    def path(self, sha256: str) -> Path: ...
    def exists(self, sha256: str) -> bool: ...
    def delete(self, sha256: str) -> None: ...
    def stored(self) -> Iterator[str]: ...
    def clean_staging(self, older_than: float) -> int: ...


class LocalStorage:
    """Local disk: `sha256/ab/cd/<digest>`, written in `tmp/` then renamed."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._tmp = root / "tmp"
        self._blobs = root / "sha256"

    def _ensure(self) -> None:
        self._tmp.mkdir(parents=True, exist_ok=True)
        self._blobs.mkdir(parents=True, exist_ok=True)

    def path(self, sha256: str) -> Path:
        if not _SHA256.match(sha256):
            raise ValueError("invalid digest")
        return self._blobs / sha256[:2] / sha256[2:4] / sha256

    async def stage(self, chunks: AsyncIterable[bytes], max_size: int) -> Staged:
        self._ensure()
        digest = hashlib.sha256()
        size = 0
        room = Room(self._tmp)
        fd, name = tempfile.mkstemp(dir=self._tmp, prefix="envoi-")
        path = Path(name)
        try:
            with os.fdopen(fd, "wb") as out:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > max_size:
                        raise TooLarge
                    room.take(len(chunk))
                    digest.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            # Short local writes: no separate thread for each chunk.
            path.unlink(missing_ok=True)  # noqa: ASYNC240
            raise
        return Staged(path, digest.hexdigest(), size)

    def commit(self, staged: Staged) -> None:
        """Puts the content in its place (replaces it if there: same digest, same content)."""
        target = self.path(staged.sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staged.path, target)

    def exists(self, sha256: str) -> bool:
        return self.path(sha256).is_file()

    def delete(self, sha256: str) -> None:
        self.path(sha256).unlink(missing_ok=True)

    def stored(self) -> Iterator[str]:
        if not self._blobs.is_dir():
            return
        for path in self._blobs.glob("*/*/*"):
            if _SHA256.match(path.name):
                yield path.name

    def clean_staging(self, older_than: float) -> int:
        """Deletes interrupted uploads (process stopped during an upload)."""
        if not self._tmp.is_dir():
            return 0
        horizon = time.time() - older_than
        removed = 0
        for path in self._tmp.iterdir():
            try:
                if path.stat().st_mtime < horizon:
                    path.unlink()
                    removed += 1
            except FileNotFoundError:
                continue
        return removed
