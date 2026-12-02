"""Service public du module files : envoi, lecture, références depuis les pages, ménage."""

import asyncio
import logging
import re
import struct
import time
import unicodedata
from collections.abc import AsyncIterable, Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import any_, bindparam, delete, exists, func, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from trameo.files.models import Attachment, AttachmentRef, Blob
from trameo.files.storage import FileStorage, Staged

logger = logging.getLogger(__name__)

MAX_NAME: Final = 255
_MEDIA_TYPE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# Types affichés dans la page ; tout le reste est envoyé en téléchargement.
INLINE_TYPES: Final = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "image/avif",
        "image/svg+xml",
        "image/bmp",
        "image/x-icon",
        "application/pdf",
    }
)
INLINE_PREFIXES: Final = ("audio/", "video/")


class AttachmentConflict(Exception):
    """Identifiant déjà pris par un autre contenu, ou par un autre espace."""


@dataclass(frozen=True, slots=True)
class AttachmentInfo:
    id: UUID
    workspace_id: UUID
    sha256: str
    name: str
    media_type: str
    size: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class GcReport:
    released: int = 0
    restored: int = 0
    attachments: int = 0
    blobs: int = 0
    stray: int = 0


def clean_name(name: str) -> str:
    """Nom affiché : sans caractères de contrôle ni chemin, 255 caractères au plus."""
    name = unicodedata.normalize("NFC", _CONTROL.sub("", name)).strip()
    name = name.replace("/", "-").replace("\\", "-")
    return name[:MAX_NAME] or "fichier"


def clean_media_type(value: str | None) -> str:
    if not value:
        return "application/octet-stream"
    media = value.split(";", 1)[0].strip().lower()
    return media if _MEDIA_TYPE.match(media) else "application/octet-stream"


def is_inline(media_type: str) -> bool:
    return media_type in INLINE_TYPES or media_type.startswith(INLINE_PREFIXES)


def _lock_key(sha256: str) -> int:
    """Clé du verrou consultatif qui protège un contenu (8 premiers octets de l'empreinte)."""
    value: int = struct.unpack(">q", bytes.fromhex(sha256[:16]))[0]
    return value


async def _lock(conn: AsyncConnection, sha256: str) -> None:
    await conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _lock_key(sha256)})


def _info(row: Any) -> AttachmentInfo:
    return AttachmentInfo(
        id=row.id,
        workspace_id=row.workspace_id,
        sha256=row.sha256,
        name=row.name,
        media_type=row.media_type,
        size=row.size,
        created_at=row.created_at,
    )


class FileService:
    def __init__(self, engine: AsyncEngine, storage: FileStorage, max_size: int) -> None:
        self._engine = engine
        self.storage = storage
        self.max_size = max_size

    async def upload(
        self,
        workspace_id: UUID,
        attachment_id: UUID,
        *,
        name: str,
        media_type: str | None,
        chunks: AsyncIterable[bytes],
        user_id: UUID | None,
    ) -> tuple[AttachmentInfo, bool]:
        """Reçoit un fichier joint. Renvoie l'information et `True` s'il vient d'être créé.

        Rejouable : le même contenu sous le même identifiant renvoie l'existant.
        Lève `TooLarge` ou `AttachmentConflict`.
        """
        existing = await self.get(attachment_id)
        if existing is not None and existing.workspace_id != workspace_id:
            raise AttachmentConflict
        staged = await self.storage.stage(chunks, self.max_size)
        try:
            return await self._record(
                staged, workspace_id, attachment_id, clean_name(name), media_type, user_id
            )
        finally:
            staged.discard()

    async def _record(
        self,
        staged: Staged,
        workspace_id: UUID,
        attachment_id: UUID,
        name: str,
        media_type: str | None,
        user_id: UUID | None,
    ) -> tuple[AttachmentInfo, bool]:
        async with self._engine.begin() as conn:
            await _lock(conn, staged.sha256)
            blob = insert(Blob).values(sha256=staged.sha256, size=staged.size)
            await conn.execute(
                blob.on_conflict_do_update(
                    index_elements=[Blob.sha256], set_={"used_at": func.now()}
                )
            )
            inserted = (
                await conn.execute(
                    insert(Attachment)
                    .values(
                        id=attachment_id,
                        workspace_id=workspace_id,
                        sha256=staged.sha256,
                        name=name,
                        media_type=clean_media_type(media_type),
                        size=staged.size,
                        uploaded_by=user_id,
                    )
                    .on_conflict_do_nothing(index_elements=[Attachment.id])
                    .returning(Attachment)
                )
            ).first()
            row = inserted
            if row is None:
                row = (
                    await conn.execute(select(Attachment).where(Attachment.id == attachment_id))
                ).one()
                if row.workspace_id != workspace_id or row.sha256 != staged.sha256:
                    raise AttachmentConflict
            # Sous le verrou : le ménage ne peut pas effacer ce contenu en même temps.
            if not self.storage.exists(staged.sha256):
                self.storage.commit(staged)
        return _info(row), inserted is not None

    async def get(self, attachment_id: UUID) -> AttachmentInfo | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(Attachment).where(Attachment.id == attachment_id))
            ).first()
            return None if row is None else _info(row)

    async def get_many(self, ids: Collection[UUID]) -> dict[UUID, AttachmentInfo]:
        if not ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(Attachment).where(Attachment.id.in_(list(ids))))
            return {row.id: _info(row) for row in rows}

    async def referencing_workspaces(self, attachment_id: UUID) -> set[UUID]:
        """Workspaces with a page that cites this file through a granted citation."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AttachmentRef.workspace_id)
                .where(
                    AttachmentRef.attachment_id == attachment_id,
                    AttachmentRef.workspace_id.is_not(None),
                    AttachmentRef.granted.is_(True),
                )
                .distinct()
            )
            return {row[0] for row in rows if row[0] is not None}

    async def replace_refs(
        self,
        page_id: UUID,
        workspace_id: UUID | None,
        attachment_ids: Collection[UUID],
        granted: Collection[UUID] = (),
    ) -> None:
        """Records the files a page cites; those in `granted` give read access (ADR 0008)."""
        allowed = set(granted)
        async with self._engine.begin() as conn:
            await conn.execute(delete(AttachmentRef).where(AttachmentRef.page_id == page_id))
            if attachment_ids:
                await conn.execute(
                    insert(AttachmentRef)
                    .values(
                        [
                            {
                                "attachment_id": a,
                                "page_id": page_id,
                                "workspace_id": workspace_id,
                                "granted": a in allowed,
                            }
                            for a in attachment_ids
                        ]
                    )
                    .on_conflict_do_nothing()
                )

    async def page_refs(self, page_id: UUID) -> set[UUID]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AttachmentRef.attachment_id).where(AttachmentRef.page_id == page_id)
            )
            return {row[0] for row in rows}

    async def granted_refs(self, page_id: UUID) -> set[UUID]:
        """Files this page cites with a granted citation."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AttachmentRef.attachment_id).where(
                    AttachmentRef.page_id == page_id, AttachmentRef.granted.is_(True)
                )
            )
            return {row[0] for row in rows}

    async def collect_garbage(
        self,
        live_pages: Collection[UUID],
        *,
        grace: timedelta,
        blob_grace: timedelta = timedelta(days=1),
        now: datetime | None = None,
    ) -> GcReport:
        """Ménage (ADR 0008) : marque les fichiers joints qu'aucune page existante ne contient,
        supprime ceux marqués depuis plus de `grace`, puis les contenus inutilisés."""
        now = now or datetime.now(UTC)
        pages = bindparam("live", value=list(live_pages), type_=ARRAY(AttachmentRef.page_id.type))
        live = exists().where(
            AttachmentRef.attachment_id == Attachment.id, AttachmentRef.page_id == any_(pages)
        )
        async with self._engine.begin() as conn:
            restored = await conn.execute(
                update(Attachment)
                .where(Attachment.released_at.is_not(None), live)
                .values(released_at=None)
            )
            released = await conn.execute(
                update(Attachment)
                .where(Attachment.released_at.is_(None), ~live)
                .values(released_at=now)
            )
            gone = list(
                (
                    await conn.execute(
                        delete(Attachment)
                        .where(Attachment.released_at <= now - grace, ~live)
                        .returning(Attachment.id)
                    )
                ).scalars()
            )
            if gone:
                await conn.execute(
                    delete(AttachmentRef).where(AttachmentRef.attachment_id.in_(gone))
                )
        blobs = await self._delete_unused_blobs(now - blob_grace)
        stray = await self._delete_stray_files(blob_grace)
        self.storage.clean_staging(blob_grace.total_seconds())
        return GcReport(
            released=released.rowcount,
            restored=restored.rowcount,
            attachments=len(gone),
            blobs=blobs,
            stray=stray,
        )

    async def _delete_unused_blobs(self, before: datetime) -> int:
        unused = ~exists().where(Attachment.sha256 == Blob.sha256)
        async with self._engine.connect() as conn:
            candidates = list(
                (
                    await conn.execute(select(Blob.sha256).where(unused, Blob.used_at <= before))
                ).scalars()
            )
        deleted = 0
        for sha256 in candidates:
            async with self._engine.begin() as conn:
                await _lock(conn, sha256)
                row = (
                    await conn.execute(
                        delete(Blob)
                        .where(Blob.sha256 == sha256, unused, Blob.used_at <= before)
                        .returning(Blob.sha256)
                    )
                ).first()
                if row is not None:
                    self.storage.delete(sha256)
                    deleted += 1
        return deleted

    async def _delete_stray_files(self, older_than: timedelta) -> int:
        """Fichiers sur disque sans contenu en base (envoi interrompu après l'écriture)."""
        horizon = time.time() - older_than.total_seconds()
        stored = [
            sha
            for sha in self.storage.stored()
            if self._mtime(sha) is not None and (self._mtime(sha) or 0) < horizon
        ]
        removed = 0
        for start in range(0, len(stored), 1000):
            batch = stored[start : start + 1000]
            async with self._engine.connect() as conn:
                known = set(
                    (
                        await conn.execute(select(Blob.sha256).where(Blob.sha256.in_(batch)))
                    ).scalars()
                )
            for sha256 in batch:
                if sha256 in known:
                    continue
                async with self._engine.begin() as conn:
                    await _lock(conn, sha256)
                    again = (
                        await conn.execute(select(Blob.sha256).where(Blob.sha256 == sha256))
                    ).first()
                    if again is None:
                        self.storage.delete(sha256)
                        removed += 1
        return removed

    def _mtime(self, sha256: str) -> float | None:
        try:
            return self.storage.path(sha256).stat().st_mtime
        except FileNotFoundError:
            return None


@dataclass(slots=True)
class ReferenceProjector:
    """Relève les fichiers joints d'une page peu après chaque modification de son contenu.

    Les rafales (frappe au clavier) sont regroupées : une lecture du document par page et
    par fenêtre de `delay` secondes, et une écriture seulement si la liste a changé.

    A citation of a file from another workspace is granted only if every writer of the
    batch may read that file (`may_read`); `None` as a writer is the server itself.
    Ungranted citations are checked again at the next change of the page.
    """

    service: FileService
    extract: Callable[[Any], set[UUID]]
    workspace_of: Callable[[UUID], Awaitable[UUID | None]]
    may_read: Callable[[UUID, AttachmentInfo], Awaitable[bool]]
    delay: float = 2.0
    _pending: dict[UUID, Any] = field(default_factory=dict)
    _writers: dict[UUID, set[UUID | None]] = field(default_factory=dict)
    _tasks: dict[UUID, asyncio.Task[None]] = field(default_factory=dict)
    _known: dict[UUID, frozenset[UUID]] = field(default_factory=dict)

    def notify(self, page_id: UUID, doc: Any, writer: UUID | None) -> None:
        self._pending[page_id] = doc
        self._writers.setdefault(page_id, set()).add(writer)
        if page_id not in self._tasks:
            self._tasks[page_id] = asyncio.create_task(self._run(page_id))

    async def _granted(
        self,
        page_id: UUID,
        workspace_id: UUID | None,
        ids: frozenset[UUID],
        writers: set[UUID | None],
    ) -> set[UUID]:
        """The citations that give read access: files of the page's own workspace, those
        already granted, and those every writer could read."""
        before = await self.service.granted_refs(page_id)
        found = await self.service.get_many(ids)
        granted: set[UUID] = set()
        for attachment_id in ids:
            info = found.get(attachment_id)
            if info is None:
                continue  # not uploaded yet: decided at a later change
            if info.workspace_id == workspace_id or attachment_id in before:
                granted.add(attachment_id)
                continue
            for writer in writers:
                if writer is not None and not await self.may_read(writer, info):
                    break
            else:
                granted.add(attachment_id)
        return granted

    async def _run(self, page_id: UUID) -> None:
        try:
            await asyncio.sleep(self.delay)
            doc = self._pending.pop(page_id, None)
            writers = self._writers.pop(page_id, set())
            if doc is None:
                return
            ids = frozenset(self.extract(doc))
            if self._known.get(page_id) == ids:
                return
            workspace_id = await self.workspace_of(page_id)
            granted = await self._granted(page_id, workspace_id, ids, writers)
            await self.service.replace_refs(page_id, workspace_id, ids, granted)
            # Settled: every citation is granted, nothing to check again until it changes.
            if workspace_id is not None and ids <= granted:
                if len(self._known) > 50_000:
                    self._known.clear()
                self._known[page_id] = ids
        except Exception:
            logger.exception("relevé des fichiers joints de la page %s impossible", page_id)
        finally:
            self._tasks.pop(page_id, None)
            # Modifiée pendant le relevé : on recommence.
            if page_id in self._pending:
                self._tasks[page_id] = asyncio.create_task(self._run(page_id))

    async def flush(self) -> None:
        while self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)
