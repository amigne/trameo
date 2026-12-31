"""Import runner (ADR 0010): reading the archive, then writing into the workspace.

One import at a time per instance, in the API process (where the sync hub lives). Writing
follows an order that never leaves a dangling link: attached files, page content, then a
single update of the tree, broadcast to the connected clients.
"""

import asyncio
import contextlib
import logging
import shutil
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID, uuid4

import httpx
from pycrdt import Doc, XmlFragment

from trameo.access import allows
from trameo.api.bootstrap import NOBODY
from trameo.api.trameo_import import TrameoTask
from trameo.blocks import write_fragment
from trameo.core.disk import DiskFull
from trameo.core.errors import unexpected
from trameo.core.i18n import language_of, speaking, tr
from trameo.documents import CONTENT, NewItem, add_items, read_tree
from trameo.documents.properties import Losses, write_database
from trameo.files import QuotaExceeded, TooLarge
from trameo.jobs.reading import member_users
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
from trameo.transfer.people import Member, PersonQuestion, people_questions, resolve_people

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


# An import waiting for the people of the source to be mapped (#26) is dropped after this.
# A paused import holds its whole plan and the archive it reads files from in memory, so
# the wait is short and only a few may wait at once (#678).
WAITING_SECONDS = 2 * 3600
MAX_WAITING = 20
# One import runs at a time: this long at most, so that the others get their turn.
MAX_SECONDS = 12 * 3600
# How often waiting imports are checked for expiry.
SWEEP_SECONDS = 300


@dataclass(slots=True)
class _Paused:
    """An import read but not written, waiting for answers about people (#26): the plan
    and what it reads files from stay in memory."""

    task: _Task
    plan: Plan
    root_title: str | None
    questions: list[PersonQuestion]
    since: float


class _Resume:
    """A paused import, answered: written from its plan with the people chosen."""

    def __init__(self, paused: _Paused, answers: dict[str, UUID | None]) -> None:
        self.paused = paused
        self.answers = answers

    async def plan(
        self, job: ImportInfo, max_file: int | None, progress: Progress
    ) -> tuple[Plan, str | None]:
        del job, max_file, progress
        return self.paused.plan, self.paused.root_title

    async def close(self) -> None:
        await self.paused.task.close()


class NotWaiting(Exception):
    """The import is not waiting for answers (any more)."""


class Importer:
    def __init__(self, services: Services) -> None:
        self.services = services
        self._queue: asyncio.Queue[tuple[UUID, _Task | TrameoTask]] = asyncio.Queue()
        self._paused: dict[UUID, _Paused] = {}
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

    async def _loop(self) -> None:
        while True:
            try:
                job_id, task = await asyncio.wait_for(self._queue.get(), SWEEP_SECONDS)
            except TimeoutError:
                await self.expire()
                continue
            try:
                job = await self.services.imports.get(job_id)
                if job is not None and job.status == "pending":
                    await self.run(job, task)
            except BaseException as exc:
                if not unexpected(exc):
                    raise
                logger.exception("import %s: unexpected failure", job_id)
            finally:
                # A paused import keeps its archive until it is answered or dropped.
                if job_id not in self._paused:
                    try:
                        await task.close()
                    except Exception:
                        logger.exception("import %s: cleanup failed", job_id)
                self._queue.task_done()

    def questions(self, job_id: UUID) -> list[PersonQuestion] | None:
        paused = self._paused.get(job_id)
        return paused.questions if paused is not None else None

    async def answer(self, job_id: UUID, answers: dict[str, UUID | None]) -> None:
        """Writes a paused import (#26) with the members chosen for the people of the
        source; a person not answered is not kept."""
        paused = self._paused.pop(job_id, None)
        if paused is None:
            raise NotWaiting
        await self.services.imports.update(job_id, status="pending", phase="")
        self._queue.put_nowait((job_id, _Resume(paused, answers)))

    async def cancel(self, job_id: UUID) -> None:
        """Drops a paused import: nothing was written; its archive is deleted."""
        paused = self._paused.pop(job_id, None)
        if paused is None:
            raise NotWaiting
        await self.services.imports.update(job_id, status="cancelled", phase="", report={})
        await paused.task.close()

    async def expire(self, now: float | None = None) -> None:
        """Drops the imports that waited for answers too long."""
        current = time.monotonic() if now is None else now
        for job_id, paused in list(self._paused.items()):
            if current - paused.since < WAITING_SECONDS:
                continue
            del self._paused[job_id]
            await self.services.imports.update(
                job_id,
                status="interrupted",
                phase="",
                report={},
                error="The import waited too long for an answer: send the archive again.",
                error_code="import_expired",
                error_params={},
            )
            try:
                await paused.task.close()
            except Exception:
                logger.exception("import %s: cleanup failed", job_id)

    async def run(self, job: ImportInfo, task: _Task | TrameoTask) -> None:
        jobs = self.services.imports
        await jobs.update(job.id, status="running", phase="reading")
        limit: asyncio.Timeout | None = None
        try:
            # What the import writes (warnings, default titles) is in the language of the
            # person who started it (ADR 0027).
            report: dict[str, Any] | None
            async with asyncio.timeout(MAX_SECONDS) as limit:
                await self._check_rights(job)
                with speaking(await self._language(job.user_id)):
                    if isinstance(task, TrameoTask):
                        report = await task.write(self.services, job, self._progress(job))
                    else:
                        report = await self._run(job, task)
                        if report is None:
                            return
        except (ArchiveError, DiskFull) as exc:
            await jobs.update(
                job.id,
                status="failed",
                error=exc.message,
                error_code=exc.code,
                error_params=exc.params,
            )
            return
        except BaseException as exc:
            if not unexpected(exc):
                raise
            if limit is not None and limit.expired():
                logger.warning("import %s: stopped after %s seconds", job.id, MAX_SECONDS)
                code, error = "import_too_long", "The import took too long and was stopped."
            else:
                logger.exception("import %s: failed", job.id)
                code, error = "import_failed", "Unexpected error during the import (see the log)."
            await jobs.update(
                job.id, status="failed", error=error, error_code=code, error_params={}
            )
            return
        await jobs.update(
            job.id, status="done", phase="", folder_id=report.pop("folder_id"), report=report
        )

    async def _check_rights(self, job: ImportInfo) -> None:
        """An import may have waited for hours: whoever started it can still write there."""
        services = self.services
        if job.user_id is not None:
            user = await services.identity.get_user(job.user_id)
            role = await services.access.workspace_role(job.user_id, job.workspace_id)
            if user is not None and not user.disabled and allows(role, "write"):
                return
        raise ArchiveError(
            "You can no longer write in this workspace: nothing was imported.",
            code="import_refused",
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

    async def _run(self, job: ImportInfo, task: _Task) -> dict[str, Any] | None:
        """The report of the import; None when it waits for answers about people (#26)."""
        services = self.services
        settings = services.settings
        progress = self._progress(job)

        plan, root_title = await task.plan(job, settings.max_upload_bytes, progress)
        # Reading may have taken hours.
        await self._check_rights(job)
        members = await _members(services, job.workspace_id)
        if isinstance(task, _Resume):
            answers = task.answers
        else:
            questions = people_questions(plan, members, job.user_id)
            if questions:
                if len(self._paused) >= MAX_WAITING:
                    raise ArchiveError(
                        "Too many imports are waiting for answers right now; try again later.",
                        code="import_too_many_waiting",
                    )
                self._paused[job.id] = _Paused(task, plan, root_title, questions, time.monotonic())
                await services.imports.update(
                    job.id,
                    status="waiting",
                    phase="people",
                    report={"people": [_question_json(q) for q in questions]},
                )
                return None
            answers = {}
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
        resolve_people(plan, members, answers)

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
        # The files each cites, not the documents: an import may write thousands.
        written: dict[UUID, frozenset[UUID]] = {}
        extract = services.references.extract
        for item in pages:
            if item.content is not None and sizes:
                _set_image_sizes(item.content, sizes)
            update, cited = await asyncio.to_thread(_written, item.content or _EMPTY, extract)
            item.content = None
            await services.hub.apply_server_update(str(item.id), update, job.user_id or NOBODY)
            written[item.id] = cited
            done += 1
            if done % 20 == 0:
                await services.imports.update(job.id, done=done)

        # Contents of synced blocks (ADR 0028), documents of their own like pages.
        for synced in plan.synced:
            if sizes:
                _set_image_sizes(synced.content, sizes)
            update, cited = await asyncio.to_thread(_written, synced.content, extract)
            await services.hub.apply_server_update(str(synced.id), update, job.user_id or NOBODY)
            written[synced.id] = cited

        for database in databases:
            db_doc: Doc[Any] = Doc()
            losses = Losses()
            write_database(
                db_doc,
                database.columns,
                [(row.id, row.properties) for row in rows[database.id]],
                database.views,
                losses,
            )
            for warning in losses.warnings():
                plan.warn(f"{database.title} · {warning}")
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
        losses = Losses()
        update = add_items(
            loaded.doc,
            items,
            under,
            plan.tag_colors,
            plan.collections,
            created_by=job.user_id,
            synced=[synced.id for synced in plan.synced],
            default_width=workspace.default_page_width,
            losses=losses,
        )
        for warning in losses.warnings():
            plan.warn(warning)
        await services.hub.apply_server_update(workspace.root_doc_id, update, job.user_id or NOBODY)
        await services.projector.flush()
        # File references found before the tree had no workspace.
        # Citations are checked against the account that started the import: an archive
        # cannot give access to a file of another workspace.
        writer = job.user_id or NOBODY
        for page_id, cited in written.items():
            services.references.notify(page_id, cited, writer)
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


def _written(content: Any, extract: Callable[[Any], set[UUID]]) -> tuple[bytes, frozenset[UUID]]:
    """A page of this content, as an update, and the files it cites."""
    doc: Doc[Any] = Doc()
    write_fragment(doc.get(CONTENT, type=XmlFragment), content)
    return doc.get_update(), frozenset(extract(doc))


def _question_json(question: PersonQuestion) -> dict[str, Any]:
    return {
        "key": question.key,
        "label": question.label,
        "email": question.email,
        "count": question.count,
        "columns": question.columns[:20],
        "suggested": str(question.suggested) if question.suggested else None,
    }


_EMPTY: dict[str, Any] = {"type": "doc", "content": [{"type": "paragraph"}]}


async def _members(services: Services, workspace_id: UUID) -> list[Member]:
    users = await member_users(services.access, services.identity, workspace_id)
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
