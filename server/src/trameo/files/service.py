"""Public service of the files module: upload, download, references from pages, cleanup."""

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

from sqlalchemy import any_, bindparam, delete, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from trameo.core.debounce import Debouncer
from trameo.files.models import Attachment, AttachmentHistoryRef, AttachmentRef, Blob
from trameo.files.storage import FileStorage, Staged, TooLarge

logger = logging.getLogger(__name__)

MAX_NAME: Final = 255
_MEDIA_TYPE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# A writer that may read nothing.
_NO_ACCOUNT: Final = UUID(int=0)

# Types displayed in the page; everything else is sent as a download.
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


# Ids per statement (PostgreSQL limits bound parameters).
_BATCH = 5000


class AttachmentConflict(Exception):
    """Id already taken by another content, or by another workspace."""


class QuotaExceeded(Exception):
    """The file would take its uploader past their storage quota (#290, #470)."""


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
    """Shown name: without control characters or path, 255 characters at most."""
    name = unicodedata.normalize("NFC", _CONTROL.sub("", name)).strip()
    name = name.replace("/", "-").replace("\\", "-")
    return name[:MAX_NAME] or "file"


def clean_media_type(value: str | None) -> str:
    if not value:
        return "application/octet-stream"
    media = value.split(";", 1)[0].strip().lower()
    return media if _MEDIA_TYPE.match(media) else "application/octet-stream"


# Images a page can show as its cover (#29): no SVG, which may carry scripts.
RASTER_IMAGES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif"})


def is_inline(media_type: str) -> bool:
    return media_type in INLINE_TYPES or media_type.startswith(INLINE_PREFIXES)


def _lock_key(sha256: str) -> int:
    """Key of the advisory lock that protects a content (first 8 bytes of the digest)."""
    value: int = struct.unpack(">q", bytes.fromhex(sha256[:16]))[0]
    return value


async def _lock(conn: AsyncConnection, sha256: str) -> None:
    await conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _lock_key(sha256)})


async def _lock_quota(conn: AsyncConnection, user_id: UUID) -> None:
    """One file of an account recorded at a time, against its quota (#470)."""
    await conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:user AS text), 290))"),
        {"user": str(user_id)},
    )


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
        quota: int | None = None,
    ) -> tuple[AttachmentInfo, bool]:
        """Receives an attached file. Returns the information and `True` if it was just created.

        Can be replayed: the same content under the same id returns the existing one.
        `quota`: the bytes `user_id`'s files may take in all, checked while the content
        arrives and again when it is recorded (#470).
        Raises `TooLarge`, `QuotaExceeded` or `AttachmentConflict`.
        """
        existing = await self.get(attachment_id)
        if existing is not None and existing.workspace_id != workspace_id:
            raise AttachmentConflict
        room = None
        if quota is not None and user_id is not None and existing is None:
            room = quota - (await self.used_by([user_id]))[user_id]
        else:
            quota = None
        try:
            staged = await self.storage.stage(
                chunks, self.max_size if room is None else max(0, min(self.max_size, room))
            )
        except TooLarge:
            if room is not None and room < self.max_size:
                raise QuotaExceeded from None
            raise
        try:
            return await self._record(
                staged, workspace_id, attachment_id, clean_name(name), media_type, user_id, quota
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
        quota: int | None = None,
    ) -> tuple[AttachmentInfo, bool]:
        async with self._engine.begin() as conn:
            if quota is not None and user_id is not None:
                # Parallel uploads of the account wait here, then see each other's files.
                await _lock_quota(conn, user_id)
                taken = (
                    await conn.execute(select(Attachment.id).where(Attachment.id == attachment_id))
                ).first()
                used = (
                    await conn.execute(
                        select(func.coalesce(func.sum(Attachment.size), 0)).where(
                            Attachment.uploaded_by == user_id
                        )
                    )
                ).scalar_one()
                if taken is None and int(used) + staged.size > quota:
                    raise QuotaExceeded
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
            # Under the lock: cleanup cannot erase this content at the same time.
            if not self.storage.exists(staged.sha256):
                self.storage.commit(staged)
        return _info(row), inserted is not None

    async def copy(
        self, attachment_id: UUID, workspace_id: UUID, new_id: UUID, user_id: UUID | None
    ) -> AttachmentInfo | None:
        """A copy of an attached file in another workspace, under a new id (#414): the
        content is stored once, so only the record is copied. None if the file is gone."""
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(select(Attachment).where(Attachment.id == attachment_id))
            ).first()
            if row is None:
                return None
            await _lock(conn, row.sha256)
            await conn.execute(
                update(Blob).where(Blob.sha256 == row.sha256).values(used_at=func.now())
            )
            copied = (
                await conn.execute(
                    insert(Attachment)
                    .values(
                        id=new_id,
                        workspace_id=workspace_id,
                        sha256=row.sha256,
                        name=row.name,
                        media_type=row.media_type,
                        size=row.size,
                        uploaded_by=user_id,
                    )
                    .returning(Attachment)
                )
            ).one()
        return _info(copied)

    async def get(self, attachment_id: UUID) -> AttachmentInfo | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(Attachment).where(Attachment.id == attachment_id))
            ).first()
            return None if row is None else _info(row)

    async def get_many(self, ids: Collection[UUID]) -> dict[UUID, AttachmentInfo]:
        if not ids:
            return {}
        found: dict[UUID, AttachmentInfo] = {}
        wanted = list(ids)
        async with self._engine.connect() as conn:
            for start in range(0, len(wanted), _BATCH):
                rows = await conn.execute(
                    select(Attachment).where(Attachment.id.in_(wanted[start : start + _BATCH]))
                )
                found.update((row.id, _info(row)) for row in rows)
        return found

    async def images(
        self, workspace_id: UUID, query: str = "", offset: int = 0, limit: int = 40
    ) -> list[AttachmentInfo]:
        """The images of a workspace that its pages use (content, covers, icons, file
        properties), most recent first, by name (#29). Raster images only."""
        cited = (
            select(AttachmentRef.attachment_id)
            .where(
                AttachmentRef.attachment_id == Attachment.id,
                AttachmentRef.workspace_id == workspace_id,
            )
            .exists()
        )
        statement = select(Attachment).where(
            Attachment.workspace_id == workspace_id,
            Attachment.media_type.in_(sorted(RASTER_IMAGES)),
            Attachment.released_at.is_(None),
            cited,
        )
        words = query.strip()
        if words:
            escaped = words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            statement = statement.where(Attachment.name.ilike(f"%{escaped}%", escape="\\"))
        statement = (
            statement.order_by(Attachment.created_at.desc(), Attachment.id.desc())
            .offset(max(0, offset))
            .limit(max(1, min(limit, 100)))
        )
        async with self._engine.connect() as conn:
            return [_info(row) for row in await conn.execute(statement)]

    async def used_by(self, user_ids: Collection[UUID]) -> dict[UUID, int]:
        """Bytes of the attached files each account added (#290), those of every
        workspace, until they are deleted for good."""
        if not user_ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(Attachment.uploaded_by, func.coalesce(func.sum(Attachment.size), 0))
                .where(Attachment.uploaded_by.in_(list(user_ids)))
                .group_by(Attachment.uploaded_by)
            )
            found = {row[0]: int(row[1]) for row in rows}
        return {user_id: found.get(user_id, 0) for user_id in user_ids}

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
                    insert(AttachmentRef).on_conflict_do_nothing(),
                    [
                        {
                            "attachment_id": a,
                            "page_id": page_id,
                            "workspace_id": workspace_id,
                            "granted": a in allowed,
                        }
                        for a in attachment_ids
                    ],
                )
                # The cleanup may have marked them before their use was recorded.
                cited = list(attachment_ids)
                for start in range(0, len(cited), _BATCH):
                    await conn.execute(
                        update(Attachment)
                        .where(
                            Attachment.id.in_(cited[start : start + _BATCH]),
                            Attachment.released_at.is_not(None),
                        )
                        .values(released_at=None)
                    )
                # Kept while the page exists: its past versions show these files (#87).
                history = insert(AttachmentHistoryRef)
                await conn.execute(
                    history.on_conflict_do_update(
                        index_elements=["attachment_id", "page_id"],
                        set_={
                            "granted": or_(AttachmentHistoryRef.granted, history.excluded.granted)
                        },
                    ),
                    [
                        {"attachment_id": a, "page_id": page_id, "granted": a in allowed}
                        for a in sorted(attachment_ids)
                    ],
                )

    async def drop_page_refs(self, page_ids: Collection[UUID]) -> None:
        """The pages are erased for good: they cite nothing any more."""
        ids = list(page_ids)
        async with self._engine.begin() as conn:
            for start in range(0, len(ids), _BATCH):
                await conn.execute(
                    delete(AttachmentRef).where(
                        AttachmentRef.page_id.in_(ids[start : start + _BATCH])
                    )
                )
                await conn.execute(
                    delete(AttachmentHistoryRef).where(
                        AttachmentHistoryRef.page_id.in_(ids[start : start + _BATCH])
                    )
                )

    async def recorded_refs(self, page_id: UUID) -> dict[UUID, bool]:
        """Files this page cites, and whether the citation is granted."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AttachmentRef.attachment_id, AttachmentRef.granted).where(
                    AttachmentRef.page_id == page_id
                )
            )
            return {row[0]: row[1] for row in rows}

    async def shared_in(self, workspace_id: UUID, attachment_ids: Collection[UUID]) -> set[UUID]:
        """Those of these files that a page of this workspace cites, or has cited, with a
        granted citation: its members could read them (#1070)."""
        if not attachment_ids:
            return set()
        async with self._engine.connect() as conn:
            found = await conn.execute(
                text(
                    "SELECT DISTINCT h.attachment_id FROM attachment_history_refs h"
                    " JOIN pages p ON p.id = h.page_id"
                    " WHERE h.granted AND p.workspace_id = :workspace"
                    " AND h.attachment_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"workspace": workspace_id, "ids": list(attachment_ids)},
            )
            return set(found.scalars())

    async def refused_in(
        self,
        workspace_id: UUID,
        attachment_ids: Collection[UUID],
        except_pages: Collection[UUID] = (),
    ) -> set[UUID]:
        """Those of these files that a page of this workspace, other than `except_pages`,
        cites, none with a granted citation, and that were never shared in it."""
        if not attachment_ids:
            return set()
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AttachmentRef.attachment_id)
                .where(
                    AttachmentRef.attachment_id.in_(attachment_ids),
                    AttachmentRef.workspace_id == workspace_id,
                    AttachmentRef.page_id.not_in(except_pages),
                )
                .group_by(AttachmentRef.attachment_id)
                .having(~func.bool_or(AttachmentRef.granted))
            )
            refused = set(rows.scalars())
        return refused - await self.shared_in(workspace_id, refused)

    async def granted_refs(self, page_id: UUID) -> set[UUID]:
        """Files this page cites with a granted citation."""
        return {i for i, granted in (await self.recorded_refs(page_id)).items() if granted}

    async def collect_garbage(
        self,
        live_pages: Collection[UUID],
        *,
        grace: timedelta,
        blob_grace: timedelta = timedelta(days=1),
        now: datetime | None = None,
    ) -> GcReport:
        """Cleanup (ADR 0008): marks the attached files that no existing page holds, now or in
        one of its past versions,
        deletes those marked for more than `grace`, then the unused contents."""
        now = now or datetime.now(UTC)
        pages = bindparam("live", value=list(live_pages), type_=ARRAY(AttachmentRef.page_id.type))
        cited = exists().where(
            AttachmentRef.attachment_id == Attachment.id, AttachmentRef.page_id == any_(pages)
        )
        # A file of a past version of an existing page stays (#87, ADR 0035).
        cited_before = exists().where(
            AttachmentHistoryRef.attachment_id == Attachment.id,
            AttachmentHistoryRef.page_id == any_(pages),
        )
        live = or_(cited, cited_before)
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
            for start in range(0, len(gone), _BATCH):
                batch = gone[start : start + _BATCH]
                await conn.execute(
                    delete(AttachmentRef).where(AttachmentRef.attachment_id.in_(batch))
                )
                await conn.execute(
                    delete(AttachmentHistoryRef).where(
                        AttachmentHistoryRef.attachment_id.in_(batch)
                    )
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
        """Files on disk without content in the database (upload interrupted after writing)."""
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


# A file id as it is written in an update: a citation holds it in one piece.
_WRITTEN_ID = re.compile(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class _Writers:
    """Who wrote in a page since the last projection, and which file ids."""

    def __init__(self) -> None:
        # Those whose change is not known: they may have written any id.
        self._unknown: set[UUID | None] = set()
        self._by_id: dict[UUID, set[UUID | None]] = {}

    def add(self, writer: UUID | None, written: bytes | frozenset[UUID] | None) -> None:
        """`written`: the update, or the files it cites; without it, any id."""
        if written is None:
            self._unknown.add(writer)
            return
        if isinstance(written, bytes):
            written = frozenset(UUID(i.decode()) for i in _WRITTEN_ID.findall(written))
        for attachment_id in written:
            self._by_id.setdefault(attachment_id, set()).add(writer)

    def join(self, other: _Writers) -> None:
        """Adds those of a projection that failed."""
        self._unknown |= other._unknown
        for attachment_id, writers in other._by_id.items():
            self._by_id.setdefault(attachment_id, set()).update(writers)

    def of(self, attachment_id: UUID) -> set[UUID | None]:
        """The accounts that may have cited this file; empty when nobody is known to."""
        return self._by_id.get(attachment_id, set()) | self._unknown


@dataclass(slots=True)
class ReferenceProjector:
    """Records the attached files of a page shortly after each change of its content.

    Bursts (typing) are grouped: one read of the document per page and per window of
    `delay` seconds, and a write only if the list changed.

    A citation of a file from another workspace is granted only if every account that wrote
    it in the batch may read that file (`may_read`); `None` as a writer is the server itself.
    Once refused, it stays so whoever changes the page next: the file must be removed from
    the page, then cited again by someone who can read it. The same holds between the pages of
    a workspace: a copy of a page does not decide for the page it comes from. A file cited
    before its upload is decided at the first change that follows it, for those who cited it.
    A file granted once in the workspace is granted in its other pages too: its members could
    read it (#1070).

    An import or a transfer gives the list again once the page is in the tree of its
    workspace. It was read before: someone may have changed the page since, and the list
    read from the document, waiting or already recorded, is then the one kept (#896).
    """

    service: FileService
    extract: Callable[[Any], set[UUID]]
    workspace_of: Callable[[UUID], Awaitable[UUID | None]]
    may_read: Callable[[UUID, AttachmentInfo], Awaitable[bool]]
    delay: float = 2.0
    _writers: dict[UUID, _Writers] = field(default_factory=dict)
    # The last list of each page: settled, or to be checked again.
    _known: dict[UUID, frozenset[UUID]] = field(default_factory=dict)
    _unsettled: dict[UUID, frozenset[UUID]] = field(default_factory=dict)
    # Who cited the files that are not uploaded yet, by page.
    _awaited: dict[UUID, dict[UUID, set[UUID | None]]] = field(default_factory=dict)
    _debouncer: Debouncer[UUID, Any] = field(init=False)

    def __post_init__(self) -> None:
        self._debouncer = Debouncer(self._record, lambda: self.delay)

    def notify(
        self, page_id: UUID, doc: Any, writer: UUID | None, update: bytes | None = None
    ) -> None:
        """`doc`: the document, or the files `writer` cites in it (a frozenset, from
        `extract`). `update`: what `writer` changed; with a document and no update, they may
        have written any citation."""
        writers = self._writers.setdefault(page_id, _Writers())
        writers.add(writer, doc if update is None and isinstance(doc, frozenset) else update)
        if isinstance(doc, frozenset):
            self._debouncer.put_if_absent(page_id, doc)
        else:
            self._debouncer.put(page_id, doc)

    def refuse(self, page_id: UUID, attachment_ids: Collection[UUID]) -> None:
        """These files, about to be cited in the page, give no access: whoever copies them
        from elsewhere does not decide for the one who cited them there."""
        if attachment_ids:
            writers = self._writers.setdefault(page_id, _Writers())
            writers.add(_NO_ACCOUNT, frozenset(attachment_ids))

    async def _granted(
        self,
        page_id: UUID,
        workspace_id: UUID | None,
        ids: frozenset[UUID],
        writers: _Writers,
        written: frozenset[UUID],
    ) -> set[UUID]:
        """The citations that give read access: files of the page's own workspace, those
        already granted, and the new ones, among those written in the batch (`written`), whose
        every writer could read the file or that the members of the workspace could already
        read in another page (#1070)."""
        before = await self.service.recorded_refs(page_id)
        found = await self.service.get_many(ids)
        new = [i for i in ids if i in found and found[i].workspace_id != workspace_id]
        shared = await self.service.shared_in(workspace_id, new) if workspace_id else set()
        granted: set[UUID] = set()
        awaited = self._awaited.pop(page_id, {})
        # Not decided yet elsewhere: not refused.
        undecided = [p for p, files in self._awaited.items() if not files.keys().isdisjoint(new)]
        elsewhere = (
            await self.service.refused_in(workspace_id, new, [page_id, *undecided])
            if workspace_id
            else set()
        )
        waiting: dict[UUID, set[UUID | None]] = {}
        for attachment_id in ids:
            info = found.get(attachment_id)
            # Refused before: whoever changed the page since did not make this citation.
            refused = attachment_id in before and attachment_id not in awaited
            authors = awaited.get(attachment_id, set()) | writers.of(attachment_id)
            if info is None:
                if authors and not refused:
                    waiting[attachment_id] = authors
                continue
            if info.workspace_id == workspace_id or before.get(attachment_id):
                granted.add(attachment_id)
                continue
            if refused or not authors or attachment_id not in written:
                continue
            if attachment_id in shared:
                granted.add(attachment_id)
                continue
            if attachment_id in elsewhere:
                continue
            for writer in authors:
                if writer is not None and not await self.may_read(writer, info):
                    break
            else:
                granted.add(attachment_id)
        if waiting:
            if len(self._awaited) > 50_000:
                self._awaited.clear()
            self._awaited[page_id] = waiting
        return granted

    async def _record(self, page_id: UUID, doc: Any) -> None:
        writers = self._writers.pop(page_id, _Writers())
        awaited = self._awaited.get(page_id)
        try:
            if isinstance(doc, frozenset):
                written = doc
                ids = self._known.get(page_id, self._unsettled.get(page_id, written))
            else:
                written = ids = frozenset(self.extract(doc))
            if self._known.get(page_id) == ids:
                return
            workspace_id = await self.workspace_of(page_id)
            granted = await self._granted(page_id, workspace_id, ids, writers, written)
            await self.service.replace_refs(page_id, workspace_id, ids, granted)
            # Settled: every citation is granted, nothing to check again until it changes.
            if workspace_id is not None and ids <= granted:
                if len(self._known) > 50_000:
                    self._known.clear()
                self._known[page_id] = ids
                self._unsettled.pop(page_id, None)
            else:
                if len(self._unsettled) > 50_000:
                    self._unsettled.clear()
                self._unsettled[page_id] = ids
                self._known.pop(page_id, None)
        except Exception:
            logger.exception("recording the attached files of page %s failed", page_id)
            # Who cited the files is kept for the next change of the page (#1069).
            self._writers.setdefault(page_id, _Writers()).join(writers)
            if awaited is None:
                self._awaited.pop(page_id, None)
            else:
                self._awaited[page_id] = awaited

    async def flush(self) -> None:
        await self._debouncer.flush()
