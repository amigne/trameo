"""Import runner (ADR 0010): reading the archive, then writing into the workspace.

One import at a time per instance, in the API process (where the sync hub lives). Writing
follows an order that never leaves a dangling link: attached files, page content, then a
single update of the tree, broadcast to the connected clients.
"""

import asyncio
import contextlib
import logging
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID, uuid4

import httpx
from pycrdt import Doc, XmlFragment

from trameo.api.bootstrap import NOBODY
from trameo.api.trameo_import import TrameoTask
from trameo.blocks import write_fragment
from trameo.core.i18n import language_of, speaking, tr
from trameo.documents import CONTENT, NewItem, add_items, read_tree
from trameo.documents.properties import write_database
from trameo.files import QuotaExceeded, TooLarge
from trameo.transfer import (
    SOURCES,
    Archive,
    ArchiveError,
    ImportInfo,
    Plan,
    PlannedItem,
    build_plan,
)
from trameo.transfer.affine_backup import Backup, is_backup
from trameo.transfer.images import image_size
from trameo.transfer.notion import NotionClient, NotionReader
from trameo.transfer.people import Member, resolve_people

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

logger = logging.getLogger(__name__)

# Sources without an archive (connectors), or of a whole workspace: their display name.
CONNECTORS = {"notion-api": "Notion", "trameo": "Trameo"}


def folder_title(source: str, root_title: str | None, now: datetime) -> str:
    """“Obsidian import — My vault — 2026-11-30”, in the language of the import."""
    label = SOURCES[source].label if source in SOURCES else CONNECTORS.get(source, source)
    when = now.date().isoformat()
    parts = [tr("{source} import", source=label), *([root_title] if root_title else []), when]
    return " — ".join(parts)[:200]


async def _one_chunk(data: bytes) -> AsyncIterator[bytes]:
    yield data


Progress = Callable[[int, int], Awaitable[None]]


class _Task(Protocol):
    """What to read for an import: an archive, or a connection to a service."""

    async def plan(
        self, job: ImportInfo, max_file: int | None, progress: Progress
    ) -> tuple[Plan, str | None]: ...

    async def close(self) -> None: ...


class _ArchiveTask:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.archive: Archive | None = None
        self.backup: Backup | None = None

    async def plan(
        self, job: ImportInfo, max_file: int | None, progress: Progress
    ) -> tuple[Plan, str | None]:
        del progress
        # An AFFiNE workspace backup (`.affine`) is a SQLite database, not an archive.
        if job.source == "affine" and await asyncio.to_thread(is_backup, self.path):
            self.backup = await asyncio.to_thread(Backup, self.path)
            return await asyncio.to_thread(self.backup.plan, max_file)
        self.archive = await asyncio.to_thread(Archive, self.path)
        return await asyncio.to_thread(build_plan, job.source, self.archive, max_file)

    async def close(self) -> None:
        if self.archive is not None:
            self.archive.close()
        if self.backup is not None:
            await asyncio.to_thread(self.backup.close)
        await asyncio.to_thread(self.path.unlink, missing_ok=True)


class _NotionTask:
    """Import through the Notion API. The token only lives here, in memory, for the time of
    the import; the downloaded files wait in a folder of the import's own."""

    def __init__(self, client: NotionClient, files_dir: Path) -> None:
        self.client = client
        self.files_dir = files_dir

    async def plan(
        self, job: ImportInfo, max_file: int | None, progress: Progress
    ) -> tuple[Plan, str | None]:
        del job
        await asyncio.to_thread(self.files_dir.mkdir, parents=True, exist_ok=True)
        reader = NotionReader(self.client, self.files_dir, max_file=max_file, progress=progress)
        return await reader.read()

    async def close(self) -> None:
        await self.client.close()
        await asyncio.to_thread(shutil.rmtree, self.files_dir, True)


class Importer:
    def __init__(self, services: Services) -> None:
        self.services = services
        self._queue: asyncio.Queue[tuple[UUID, _Task | TrameoTask]] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        # Tests replace Notion with a simulated server.
        self.notion_transport: httpx.AsyncBaseTransport | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def submit(self, job_id: UUID, archive: Path) -> None:
        self._queue.put_nowait((job_id, _ArchiveTask(archive)))

    def submit_trameo(self, job_id: UUID, archive: Path) -> None:
        """A Trameo archive (#11, ADR 0034), into the new workspace of the job."""
        self._queue.put_nowait((job_id, TrameoTask(archive)))

    def notion_client(self, token: str) -> NotionClient:
        return NotionClient(token, transport=self.notion_transport)

    def submit_notion(self, job_id: UUID, client: NotionClient) -> None:
        files_dir = self.services.settings.imports_dir / str(job_id)
        self._queue.put_nowait((job_id, _NotionTask(client, files_dir)))

    async def wait_idle(self) -> None:
        """Waits until the queue is empty (tests)."""
        await self._queue.join()

    async def _loop(self) -> None:
        while True:
            job_id, task = await self._queue.get()
            try:
                job = await self.services.imports.get(job_id)
                if job is not None and job.status == "pending":
                    await self.run(job, task)
            except Exception:
                logger.exception("import %s: unexpected failure", job_id)
            finally:
                try:
                    await task.close()
                except Exception:
                    logger.exception("import %s : nettoyage impossible", job_id)
                self._queue.task_done()

    async def run(self, job: ImportInfo, task: _Task | TrameoTask) -> None:
        jobs = self.services.imports
        await jobs.update(job.id, status="running", phase="reading")
        try:
            # What the import writes (warnings, default titles) is in the language of the
            # person who started it (ADR 0027).
            with speaking(await self._language(job.user_id)):
                if isinstance(task, TrameoTask):
                    report = await task.write(self.services, job, self._progress(job))
                else:
                    report = await self._run(job, task)
        except ArchiveError as exc:
            await jobs.update(
                job.id,
                status="failed",
                error=exc.message,
                error_code=exc.code,
                error_params=exc.params,
            )
            return
        except Exception:
            logger.exception("import %s: failed", job.id)
            await jobs.update(
                job.id,
                status="failed",
                error="Unexpected error during the import (see the log).",
                error_code="import_failed",
                error_params={},
            )
            return
        await jobs.update(
            job.id, status="done", phase="", folder_id=report.pop("folder_id"), report=report
        )

    async def _language(self, user_id: UUID | None) -> str | None:
        default = language_of(self.services.settings.default_locale)
        if user_id is None:
            return default
        user = (await self.services.identity.users_by_ids([user_id])).get(user_id)
        return (language_of(user.preferences.locale) if user else None) or default

    def _progress(self, job: ImportInfo) -> Progress:
        async def progress(done: int, total: int) -> None:
            if done % 10 == 0 or done == total:
                await self.services.imports.update(job.id, done=done, total=total)

        return progress

    async def _run(self, job: ImportInfo, task: _Task) -> dict[str, Any]:
        services = self.services
        settings = services.settings
        progress = self._progress(job)

        plan, root_title = await task.plan(job, settings.max_upload_bytes, progress)
        pages = [i for i in plan.items if i.kind == "page"]
        databases = [i for i in plan.items if i.kind == "database"]
        # Rows of a database keep their properties in its document (ADR 0016, #4).
        database_ids = {d.id for d in databases}
        rows: dict[UUID, list[PlannedItem]] = {d.id: [] for d in databases}
        for item in pages:
            if item.parent_id in database_ids:
                rows[item.parent_id].append(item)
        total = len(plan.files) + len(pages) + len(databases) + 1
        await services.imports.update(job.id, phase="files", total=total, done=0)
        workspace = await services.workspaces.get(job.workspace_id)
        if workspace is None:
            raise ArchiveError("The workspace no longer exists", code="workspace_gone")
        resolve_people(plan, await _members(services, job.workspace_id), job.user_id)

        done = 0
        uploaded = 0
        sizes: dict[str, tuple[int, int]] = {}
        for file in plan.files:
            data = await asyncio.to_thread(file.read)
            if file.media_type.startswith("image/"):
                size = image_size(data)
                if size is not None:
                    sizes[str(file.id)] = size
            try:
                await services.files.upload(
                    job.workspace_id,
                    file.id,
                    name=file.name,
                    media_type=file.media_type,
                    chunks=_one_chunk(data),
                    user_id=job.user_id,
                    # The files of an import count like uploads (#524).
                    quota=services.settings.storage_quota_bytes,
                )
                uploaded += 1
            except TooLarge:
                plan.warn(tr("File too large, ignored: {name}", name=file.name))
            except QuotaExceeded:
                plan.warn(tr("Storage quota used up, file ignored: {name}", name=file.name))
            done += 1
            if done % 20 == 0:
                await services.imports.update(job.id, done=done)

        await services.imports.update(job.id, phase="pages", done=done)
        written: dict[UUID, Doc[Any]] = {}
        for item in pages:
            if item.content is not None and sizes:
                _set_image_sizes(item.content, sizes)
            doc: Doc[Any] = Doc()
            write_fragment(doc.get(CONTENT, type=XmlFragment), item.content or _EMPTY)
            await services.hub.apply_server_update(
                str(item.id), doc.get_update(), job.user_id or NOBODY
            )
            written[item.id] = doc
            done += 1
            if done % 20 == 0:
                await services.imports.update(job.id, done=done)

        # Contents of synced blocks (ADR 0028), documents of their own like pages.
        for synced in plan.synced:
            if sizes:
                _set_image_sizes(synced.content, sizes)
            synced_doc: Doc[Any] = Doc()
            write_fragment(synced_doc.get(CONTENT, type=XmlFragment), synced.content)
            await services.hub.apply_server_update(
                str(synced.id), synced_doc.get_update(), job.user_id or NOBODY
            )
            written[synced.id] = synced_doc

        for database in databases:
            db_doc: Doc[Any] = Doc()
            write_database(
                db_doc,
                database.columns,
                [(row.id, row.properties) for row in rows[database.id]],
                database.views,
            )
            await services.hub.apply_server_update(
                str(database.id), db_doc.get_update(), job.user_id or NOBODY
            )
            done += 1

        await services.imports.update(job.id, phase="tree", done=done)
        folder = PlannedItem(
            uuid4(), "folder", folder_title(job.source, root_title, datetime.now().astimezone())
        )
        loaded = await services.store.load(workspace.root_doc_id)
        under = _valid_parent(loaded.doc, job.parent_id)
        items = [
            NewItem(
                id=folder.id,
                kind="folder",
                title=folder.title,
                parent_id=None,
            )
        ]
        for item in plan.items:
            items.append(
                NewItem(
                    id=item.id,
                    kind=item.kind,
                    title=item.title[:500],
                    parent_id=item.parent_id or folder.id,
                    icon=item.icon,
                    cover=item.cover,
                    description=item.description,
                    width=item.width,
                    template=item.template,
                    created_ms=item.created_ms,
                    edited_ms=item.edited_ms,
                    tags=tuple(item.tags),
                    aliases=tuple(item.aliases),
                    journal=item.journal,
                    properties=() if item.parent_id in database_ids else tuple(item.properties),
                )
            )
        update = add_items(
            loaded.doc,
            items,
            under,
            plan.tag_colors,
            plan.collections,
            created_by=job.user_id,
            synced=[synced.id for synced in plan.synced],
        )
        await services.hub.apply_server_update(workspace.root_doc_id, update, job.user_id or NOBODY)
        await services.projector.flush()
        # File references found before the tree had no workspace.
        # Citations are checked against the account that started the import: an archive
        # cannot give access to a file of another workspace.
        writer = job.user_id or NOBODY
        for page_id, doc in written.items():
            services.references.notify(page_id, doc, writer)
        await services.imports.update(job.id, done=total)
        tags = sorted({t for i in plan.items for t in i.tags})
        return {
            "folder_id": folder.id,
            "pages": len(pages),
            "databases": len(databases),
            "folders": len(plan.items) - len(pages) - len(databases),
            "files": uploaded,
            "imported_blocks": plan.imported_blocks,
            "tags": tags[:200],
            "warnings": plan.warnings,
        }


_EMPTY: dict[str, Any] = {"type": "doc", "content": [{"type": "paragraph"}]}


async def _members(services: Services, workspace_id: UUID) -> list[Member]:
    members = await services.access.members(workspace_id)
    users = await services.identity.users_by_ids([m.user_id for m in members])
    return [Member(uid, user.name or "", user.email or "") for uid, user in users.items()]


def _set_image_sizes(node: dict[str, Any], sizes: dict[str, tuple[int, int]]) -> None:
    """Natural dimensions of the imported images (see `trameo.transfer.images`)."""
    if node.get("type") == "image":
        attrs = node.setdefault("attrs", {})
        size = sizes.get(str(attrs.get("fileId")))
        if size is not None:
            attrs["naturalWidth"], attrs["naturalHeight"] = size
    for child in node.get("content") or []:
        _set_image_sizes(child, sizes)


def _valid_parent(doc: Doc[Any], parent_id: UUID | None) -> UUID | None:
    """The item chosen as parent, if it still exists (otherwise: the root)."""
    if parent_id is None:
        return None
    return parent_id if any(node.id == parent_id for node in read_tree(doc)) else None


async def prepare_imports(services: Services) -> None:
    """At startup: interrupted imports stay interrupted for good, and their archives are
    deleted (a half-written import cannot be resumed without the risk of duplicates)."""
    interrupted = await services.imports.interrupt_unfinished()
    if interrupted:
        logger.warning("%d import(s) interrupted by the restart", len(interrupted))
    folder = services.settings.imports_dir
    if folder.is_dir():
        for leftover in folder.iterdir():
            if leftover.is_dir():
                shutil.rmtree(leftover, ignore_errors=True)
            else:
                leftover.unlink(missing_ok=True)
