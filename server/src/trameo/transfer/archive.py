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

import bz2
import io
import lzma
import posixpath
import re
import tarfile
import tempfile
import unicodedata
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Protocol

from trameo.core.disk import Room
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


# Size of the zip directory, and of a tar's extended header (long name, pax), read at most
# (#536): both are read whole before any entry.
MAX_DIRECTORY = 64 * 1024**2
MAX_TAR_HEADER = 64 * 1024


# Memory a compressed tar may ask for its dictionary, and what its headers and padding add
# to the files it holds.
_LZMA_MEMORY = 128 * 1024**2
_TAR_OVERHEAD = 128 * 1024**2


def _too_large() -> ArchiveError:
    return ArchiveError("Archive too large once uncompressed", code="archive_too_large")


def _too_many() -> ArchiveError:
    return ArchiveError(
        f"More than {MAX_ENTRIES} files in the archive",
        code="archive_too_many_files",
        max=MAX_ENTRIES,
    )


class _Pieces(io.RawIOBase):
    """An entry of a zip, always asked for in small pieces: `zipfile` cuts to the declared
    size only after uncompressing what it was asked for, which a forged entry makes
    enormous."""

    def __init__(self, source: IO[bytes]) -> None:
        self._source = source

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        data = self._source.read(min(len(buffer), _CHUNK))
        buffer[: len(data)] = data
        return len(data)

    def close(self) -> None:
        self._source.close()
        super().close()


class _Zip:
    def __init__(self, file: IO[bytes]) -> None:
        # The end record gives the number of entries and the size of the directory:
        # checked before `ZipFile` reads them all.
        end = zipfile._EndRecData(file)  # type: ignore[attr-defined] # no public way to read it first
        if end is None:
            raise zipfile.BadZipFile("No end of central directory")
        if end[zipfile._ECD_ENTRIES_TOTAL] > MAX_MEMBERS:  # type: ignore[attr-defined]
            raise _too_many()
        if end[zipfile._ECD_SIZE] > MAX_DIRECTORY:  # type: ignore[attr-defined]
            raise _too_large()
        # The directory itself, before it is read: the count above is only what it says.
        # Where `ZipFile` reads it: right before the end record, whatever offset is given.
        start = end[zipfile._ECD_LOCATION] - end[zipfile._ECD_SIZE]  # type: ignore[attr-defined]
        if start < 0:
            raise zipfile.BadZipFile("Bad directory size")
        file.seek(start)
        left = end[zipfile._ECD_SIZE]  # type: ignore[attr-defined]
        records, tail = 0, b""
        while left > 0:
            piece = file.read(min(left, _CHUNK))
            if not piece:
                break
            left -= len(piece)
            records += (tail + piece).count(b"PK\x01\x02")
            tail = piece[-3:]
            if records > MAX_MEMBERS:
                raise _too_many()
        file.seek(0)
        self.zip = zipfile.ZipFile(file)

    def read(self, member: str) -> bytes:
        with self.open(member) as entry:
            return entry.read()

    def open(self, member: str) -> IO[bytes]:
        # The other methods cannot be uncompressed piece by piece.
        if self.zip.getinfo(member).compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise _unreadable(member)
        return io.BufferedReader(_Pieces(self.zip.open(member)), _CHUNK)


def _unreadable(member: str) -> ArchiveError:
    return ArchiveError(f"Unreadable entry: {member}", code="archive_entry_unreadable", name=member)


def _decompressor(head: bytes) -> Any:
    """What uncompresses a compressed tar, or None for a plain one."""
    if head.startswith(b"\x1f\x8b"):
        return zlib.decompressobj(wbits=31)
    if head.startswith(b"BZh"):
        return bz2.BZ2Decompressor()
    if head.startswith(b"\xfd7zXZ\x00"):
        return lzma.LZMADecompressor(memlimit=_LZMA_MEMORY)
    return None


_LONGEST_MAGIC = b"\xfd7zXZ\x00"
_NOT_ZERO = re.compile(rb"[^\0]")
_FEED = 16 * 1024
# Streams of one compressed tar: far more than a tool that compresses in parallel makes.
_MAX_STREAMS = 100_000


def _uncompressed(file: IO[bytes], out: IO[bytes], limit: int, room: Room) -> bool:
    """Writes a compressed tar to `out` uncompressed, within `limit` bytes; False for a file
    that is not compressed. Its entries are then read in any order without starting over."""
    machine = _decompressor(file.read(6))
    file.seek(0)
    if machine is None:
        return False
    written = 0
    streams = 1
    # What was read from the file, and how far it was given: by small pieces, since what a
    # stream leaves at its end is copied.
    pending, at = b"", 0
    data = b""
    try:
        while True:
            if machine.eof:
                # A file may hold several streams, one after the other (pbzip2, `cat`).
                streams += 1
                if streams > _MAX_STREAMS:
                    raise _too_large()
                at -= len(machine.unused_data)
                data = b""
                while True:
                    if len(pending) - at < len(_LONGEST_MAGIC):
                        pending, at = pending[at:] + file.read(_CHUNK), 0
                    filled = _NOT_ZERO.search(pending, at)
                    if filled is not None or not pending:
                        break
                    pending, at = b"", 0
                if filled is None:
                    break
                at = filled.start()
                if len(pending) - at < len(_LONGEST_MAGIC):
                    pending, at = pending[at:] + file.read(_CHUNK), 0
                machine = _decompressor(pending[at : at + len(_LONGEST_MAGIC)])
                if machine is None:
                    break
            if not data and getattr(machine, "needs_input", True):
                if at >= len(pending):
                    pending, at = file.read(_CHUNK), 0
                data = pending[at : at + _FEED]
                at += len(data)
                if not data:
                    if hasattr(machine, "flush"):  # what zlib still holds
                        out.write(machine.flush())
                    break
            piece = machine.decompress(data, _CHUNK)
            data = getattr(machine, "unconsumed_tail", b"")
            written += len(piece)
            if written > limit:
                raise _too_large()
            room.take(len(piece))
            out.write(piece)
    except (OSError, EOFError, zlib.error, lzma.LZMAError) as exc:
        raise tarfile.ReadError(str(exc)) from exc
    out.flush()
    out.seek(0)
    return True


class _BoundedTarInfo(tarfile.TarInfo):
    """A tar header whose extensions (GNU long names, pax headers) are bounded (#536):
    `tarfile` reads them whole, before any limit of the archive applies."""

    def _proc_member(self, tarfile_: tarfile.TarFile) -> tarfile.TarInfo:
        extended = (
            tarfile.GNUTYPE_LONGNAME,
            tarfile.GNUTYPE_LONGLINK,
            tarfile.XHDTYPE,
            tarfile.XGLTYPE,
            tarfile.SOLARIS_XHDTYPE,
        )
        if self.type in extended and self.size > MAX_TAR_HEADER:
            raise _too_large()
        return super()._proc_member(tarfile_)  # type: ignore[misc,no-any-return]


class _Tar:
    def __init__(self, file: IO[bytes]) -> None:
        self.tar = tarfile.open(  # noqa: SIM115 - closed with the archive
            fileobj=file, mode="r:", tarinfo=_BoundedTarInfo
        )
        # By name: `tarfile` searches its whole list for each one.
        self.members: dict[str, tarfile.TarInfo] = {}

    def read(self, member: str) -> bytes:
        with self.open(member) as extracted:
            return extracted.read()

    def open(self, member: str) -> IO[bytes]:
        info = self.members.get(member)
        extracted = self.tar.extractfile(info) if info is not None else None
        if extracted is None:
            raise _unreadable(member)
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

    def _add(self, file: IO[bytes], prefix: str, *, part: bool = False) -> None:
        source: _Zip | _Tar
        members: Iterator[tuple[str, int, bool]]
        if part and not zipfile.is_zipfile(file):
            # A part is a zip: a tar would be written out again, each within the whole budget.
            raise zipfile.BadZipFile("part that is not a zip")
        if zipfile.is_zipfile(file):
            file.seek(0)
            zipped = _Zip(file)
            source = zipped
            # Every entry counts, also those that repeat a name.
            members = ((i.filename, i.file_size, i.is_dir()) for i in zipped.zip.infolist())
        else:
            file.seek(0)
            plain = tempfile.TemporaryFile(dir=self._spool_dir)  # noqa: SIM115 - closed with the archive
            self._files.append(plain)
            tarred = _Tar(
                plain
                if _uncompressed(file, plain, self._budget + _TAR_OVERHEAD, Room(self._spool_dir))
                else file
            )
            source = tarred
            members = self._tar_members(tarred)
        for count, (member, size, is_dir) in enumerate(members, start=1):
            if count > MAX_MEMBERS:
                raise _too_many()
            if is_dir:
                continue
            path = clean_path(member)
            if path is None:
                continue
            if len(self.entries) >= MAX_ENTRIES:
                raise _too_many()
            self._total += size
            if self._total > self._budget:
                raise _too_large()
            full = posixpath.join(prefix, path) if prefix else path
            self.entries[full] = Entry(full, size, source, member)

    @staticmethod
    def _tar_members(tarred: _Tar) -> Iterator[tuple[str, int, bool]]:
        """The headers of a tar, read one by one (not `getmembers()`, which reads them
        all first), stopping beyond `MAX_MEMBERS`."""
        for count, member in enumerate(tarred.tar, start=1):
            if count > MAX_MEMBERS:
                raise _too_many()
            if member.isfile():
                tarred.members[member.name] = member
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
                self._add(spool, prefix="", part=True)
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
        room = Room(self._spool_dir)
        with entry.open() as source:
            while chunk := source.read(_CHUNK):
                written += len(chunk)
                if written > entry.size:
                    raise ArchiveError(
                        f"Part too large: {entry.name}",
                        code="archive_part_too_large",
                        name=entry.name,
                    )
                room.take(len(chunk))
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
