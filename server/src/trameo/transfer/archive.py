"""Safe reading of an import archive (ADR 0010).

An archive is untrusted data. Nothing is extracted to disk: each entry is read in
memory, by its normalized path. Booby-trapped paths (`..`, absolute paths, Windows
drives) are refused, and limits bound the number of entries, the size of each one and
the total uncompressed size.

Formats: zip (Obsidian, Notion, AFFiNE, Joplin as Markdown) and tar (Joplin's JEX). A
zip that only holds zips (Notion export in several parts) is opened flat.
"""

import io
import posixpath
import tarfile
import unicodedata
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

from trameo.core.errors import UserError

MAX_ENTRIES = 50_000
MAX_TOTAL = 5 * 1024**3
MAX_RATIO = 10
# A nested zip is read in memory: its size is bounded.
MAX_NESTED = 2 * 1024**3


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


@dataclass(frozen=True, slots=True)
class Entry:
    path: str
    size: int
    _source: _Source
    _member: str

    def read(self) -> bytes:
        return self._source.read(self._member)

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


class _Tar:
    def __init__(self, file: IO[bytes]) -> None:
        self.tar = tarfile.open(fileobj=file, mode="r:*")  # noqa: SIM115 - closed with the archive

    def read(self, member: str) -> bytes:
        extracted = self.tar.extractfile(member)
        if extracted is None:
            raise ArchiveError(
                f"Unreadable entry: {member}", code="archive_entry_unreadable", name=member
            )
        return extracted.read()


class Archive:
    """The files of an archive, by path. Empty folders are not in it."""

    def __init__(self, path: Path, archive_size: int | None = None) -> None:
        self._files: list[IO[bytes]] = []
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
        self._flatten_nested_zips()

    def _add(self, file: IO[bytes], prefix: str) -> None:
        source: _Zip | _Tar
        if zipfile.is_zipfile(file):
            file.seek(0)
            zipped = _Zip(file)
            source = zipped
            members = [(i.filename, i.file_size, i.is_dir()) for i in zipped.zip.infolist()]
        else:
            file.seek(0)
            tarred = _Tar(file)
            source = tarred
            members = [(m.name, m.size, not m.isfile()) for m in tarred.tar.getmembers()]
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
            buffer = io.BytesIO(entry.read())
            self._files.append(buffer)
            self._add(buffer, prefix="")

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
