"""Lecture sûre d'une archive d'import (ADR 0010).

Une archive est une donnée non fiable. Rien n'est décompressé sur le disque : chaque
entrée est lue en mémoire, par son chemin normalisé. Les chemins piégés (`..`, chemins
absolus, lecteurs Windows) sont refusés, et des limites bornent le nombre d'entrées, la
taille de chacune et la taille totale décompressée.

Formats : zip (Obsidian, Notion, AFFiNE, Joplin en Markdown) et tar (JEX de Joplin). Un
zip qui ne contient que des zips (export Notion en plusieurs parties) est ouvert à plat.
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

MAX_ENTRIES = 50_000
MAX_TOTAL = 5 * 1024**3
MAX_RATIO = 10
# Un zip imbriqué est lu en mémoire : on borne sa taille.
MAX_NESTED = 2 * 1024**3


class ArchiveError(ValueError):
    """Archive illisible ou hors limites ; le message est montré à l'utilisateur."""


def clean_path(name: str) -> str | None:
    """Chemin relatif normalisé, ou None s'il sort de l'archive ou n'est pas un fichier."""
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
        self.tar = tarfile.open(fileobj=file, mode="r:*")  # noqa: SIM115 - fermé avec l'archive

    def read(self, member: str) -> bytes:
        extracted = self.tar.extractfile(member)
        if extracted is None:
            raise ArchiveError(f"entrée illisible : {member}")
        return extracted.read()


class Archive:
    """Les fichiers d'une archive, par chemin. Les dossiers vides n'y figurent pas."""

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
            raise ArchiveError("archive illisible : ni zip ni tar") from exc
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
                raise ArchiveError(f"plus de {MAX_ENTRIES} fichiers dans l'archive")
            self._total += size
            if self._total > self._budget:
                raise ArchiveError("archive trop volumineuse une fois décompressée")
            full = posixpath.join(prefix, path) if prefix else path
            self.entries[full] = Entry(full, size, source, member)

    def _flatten_nested_zips(self) -> None:
        """Export Notion : un zip de zips (« Part-1.zip »…). On lit chaque partie à plat."""
        if not self.entries or not all(e.suffix == ".zip" for e in self.entries.values()):
            return
        nested = list(self.entries.values())
        self.entries = {}
        for entry in nested:
            if entry.size > MAX_NESTED:
                raise ArchiveError(f"partie trop volumineuse : {entry.name}")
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
