"""Safe reading of an import archive (ADR 0010).

An archive is untrusted data. Nothing is extracted to disk: each entry is read in
memory, by its normalized path. Booby-trapped paths (`..`, absolute paths, Windows
drives) are refused, and limits bound the number of entries, the size of each one and
the total uncompressed size. A note (text read whole to be converted) is bounded on its
own by `MAX_NOTE`, checked on its declared size before reading.

Formats: zip (Obsidian, Notion, AFFiNE, Joplin as Markdown) and tar (Joplin's JEX). A
zip that only holds zips (Notion export in several parts) is opened flat: each part is
spooled to an anonymous temporary file next to the archive, never held in memory.
"""

import posixpath
import tarfile
import tempfile
import unicodedata
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

from trameo.core.errors import UserError

MAX_ENTRIES = 50_000
# Every tar header (folders, links… included) is counted while listing: a tar of many
# empty headers stops early instead of being listed whole.
MAX_MEMBERS = 2 * MAX_ENTRIES
# A note is read whole, then decoded: its own bound, below the archive budget.
MAX_NOTE = 20 * 1024**2
MAX_TOTAL = 5 * 1024**3
MAX_RATIO = 10
# A nested zip is spooled to disk: its size is bounded.
MAX_NESTED = 2 * 1024**3
_CHUNK = 1024**2


class ArchiveError(UserError, ValueError):
    """An archive unreadable or out of bounds; the message is shown to the person."""

    code = "archive_invalid"


def clean_path(name: str) -> str | None:
    """Normalized relative path, or None if it leaves the archive or is not a file."""
    name = unicodedata.normalize("NFC", name.replace("\\", "/"))
    if name.endswith("/") or name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    if any(p == "__MACOSX" for p in parts) or parts[-1] in (".DS_Store", "Thumbs.db"):
        return None
    return "/".join(parts)


class _Source(Protocol):
    def read(self, member: str) -> bytes: ...

    def open(self, member: str) -> IO[bytes]: ...


@dataclass(frozen=True, slots=True)
class Entry:
    path: str
    size: int
    _source: _Source
    _member: str

    def read(self) -> bytes:
        return self._source.read(self._member)

    @property
    def too_large_for_a_note(self) -> bool:
        """Beyond `MAX_NOTE`: not to be read whole. The declared size is an upper bound,
        reading never returns more."""
        return self.size > MAX_NOTE

    def open(self) -> IO[bytes]:
        """A stream over the entry, read piece by piece."""
        return self._source.open(self._member)

    @property
    def name(self) -> str:
        return posixpath.basename(self.path)

    @property
    def suffix(self) -> str:
        return posixpath.splitext(self.path)[1].lower()


class _Zip:
    def __init__(self, file: IO[bytes]) -> None:
        self.zip = zipfile.ZipFile(file)

    def read(self, member: str) -> bytes:
        return self.zip.read(member)

    def open(self, member: str) -> IO[bytes]:
        return self.zip.open(member)


class _Tar:
    def __init__(self, file: IO[bytes]) -> None:
        self.tar = tarfile.open(fileobj=file, mode="r:*")  # noqa: SIM115 - closed with the archive

    def read(self, member: str) -> bytes:
        with self.open(member) as extracted:
            return extracted.read()

    def open(self, member: str) -> IO[bytes]:
        extracted = self.tar.extractfile(member)
        if extracted is None:
            raise ArchiveError(
                f"Unreadable entry: {member}", code="archive_entry_unreadable", name=member
            )
        return extracted


class Archive:
    """The files of an archive, by path. Empty folders are not in it."""

    def __init__(self, path: Path, archive_size: int | None = None) -> None:
        self._files: list[IO[bytes]] = []
        self._spool_dir = path.parent
        self.entries: dict[str, Entry] = {}
        self._budget = min(MAX_TOTAL, MAX_RATIO * (archive_size or path.stat().st_size))
        self._total = 0
        handle = path.open("rb")
        self._files.append(handle)
        try:
            self._add(handle, prefix="")
        except (zipfile.BadZipFile, tarfile.TarError) as exc:
            self.close()
            raise ArchiveError(
                "Unreadable archive: neither zip nor tar", code="archive_unreadable"
            ) from exc
        except Exception:
            self.close()
            raise
        try:
            self._flatten_nested_zips()
        except Exception:
            self.close()
            raise

    def _add(self, file: IO[bytes], prefix: str) -> None:
        source: _Zip | _Tar
        members: Iterator[tuple[str, int, bool]]
        if zipfile.is_zipfile(file):
            file.seek(0)
            zipped = _Zip(file)
            source = zipped
            members = ((i.filename, i.file_size, i.is_dir()) for i in zipped.zip.infolist())
        else:
            file.seek(0)
            tarred = _Tar(file)
            source = tarred
            members = self._tar_members(tarred.tar)
        for member, size, is_dir in members:
            if is_dir:
                continue
            path = clean_path(member)
            if path is None:
                continue
            if len(self.entries) >= MAX_ENTRIES:
                raise ArchiveError(
                    f"More than {MAX_ENTRIES} files in the archive",
                    code="archive_too_many_files",
                    max=MAX_ENTRIES,
                )
            self._total += size
            if self._total > self._budget:
                raise ArchiveError("Archive too large once uncompressed", code="archive_too_large")
            full = posixpath.join(prefix, path) if prefix else path
            self.entries[full] = Entry(full, size, source, member)

    @staticmethod
    def _tar_members(tar: tarfile.TarFile) -> Iterator[tuple[str, int, bool]]:
        """The headers of a tar, read one by one (not `getmembers()`, which reads them
        all first), stopping beyond `MAX_MEMBERS`."""
        for count, member in enumerate(tar, start=1):
            if count > MAX_MEMBERS:
                raise ArchiveError(
                    f"More than {MAX_ENTRIES} files in the archive",
                    code="archive_too_many_files",
                    max=MAX_ENTRIES,
                )
            yield member.name, member.size, not member.isfile()

    def _flatten_nested_zips(self) -> None:
        """Notion export: a zip of zips ("Part-1.zip"…). Each part is read flat."""
        if not self.entries or not all(e.suffix == ".zip" for e in self.entries.values()):
            return
        nested = list(self.entries.values())
        self.entries = {}
        for entry in nested:
            if entry.size > MAX_NESTED:
                raise ArchiveError(
                    f"Part too large: {entry.name}", code="archive_part_too_large", name=entry.name
                )
            spool = self._spool(entry)
            try:
                self._add(spool, prefix="")
            except (zipfile.BadZipFile, tarfile.TarError) as exc:
                raise ArchiveError(
                    f"Unreadable part: {entry.name}", code="archive_unreadable"
                ) from exc

    def _spool(self, entry: Entry) -> IO[bytes]:
        """Copy a nested part to an anonymous temporary file, by chunks, without going
        past its declared size (the budget already counts it)."""
        spool = tempfile.TemporaryFile(dir=self._spool_dir)  # noqa: SIM115 - closed with the archive
        self._files.append(spool)
        written = 0
        with entry.open() as source:
            while chunk := source.read(_CHUNK):
                written += len(chunk)
                if written > entry.size:
                    raise ArchiveError(
                        f"Part too large: {entry.name}",
                        code="archive_part_too_large",
                        name=entry.name,
                    )
                spool.write(chunk)
        spool.flush()
        spool.seek(0)
        return spool

    def __iter__(self) -> Iterator[Entry]:
        return iter(self.entries.values())

    def get(self, path: str) -> Entry | None:
        return self.entries.get(path)

    def close(self) -> None:
        for file in self._files:
            file.close()
        self._files.clear()

    def __enter__(self) -> Archive:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
