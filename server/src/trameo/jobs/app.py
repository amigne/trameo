"""procrastinate application shared by `api` (which publishes) and `worker` (which runs)."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import TYPE_CHECKING

import procrastinate
import procrastinate.jobs
from psycopg import AsyncConnection
from psycopg.rows import tuple_row

from trameo.core.config import get_settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine

    from trameo.files import FileService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _engine() -> AsyncIterator[AsyncEngine]:
    """The database, open for the run of one job."""
    from trameo.db.engine import lifespan_engine

    async with lifespan_engine(str(get_settings().database_url)) as engine:
        yield engine


def _files(engine: AsyncEngine) -> FileService:
    from trameo.core.disk import keep_free
    from trameo.files import FileService, LocalStorage

    settings = get_settings()
    keep_free(settings.min_free_disk_bytes)
    return FileService(engine, LocalStorage(settings.files_dir), settings.max_upload_bytes)


app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=get_settings().database_url_sync),
)


@app.periodic(cron="17 * * * *")
@app.task(name="trameo.files_gc", queue="maintenance")
async def files_gc(timestamp: int) -> None:
    """Cleanup of the attached files that no page holds any more (ADR 0008)."""
    del timestamp
    report = await collect_file_garbage()
    logger.info("attached files cleanup: %s", report)


@app.periodic(cron="53 * * * *")
@app.task(name="trameo.workspaces_gc", queue="maintenance")
async def workspaces_gc(timestamp: int) -> None:
    """Erases the deleted workspaces whose delay is over (#42)."""
    del timestamp
    from trameo.jobs.workspaces import erase_deleted_workspaces

    settings = get_settings()
    async with _engine() as engine:
        files = _files(engine)
        erased = await erase_deleted_workspaces(
            engine, files, grace=timedelta(days=settings.workspaces_grace_days)
        )
    if erased:
        logger.info("deleted workspaces erased: %s", erased)


@app.periodic(cron="29 3 * * *")
@app.task(name="trameo.sessions_purge", queue="maintenance")
async def sessions_purge(timestamp: int) -> None:
    """Removes the expired sessions (#209): they are refused, but stayed in the database."""
    del timestamp
    from trameo.identity import IdentityService

    async with _engine() as engine:
        removed = await IdentityService(engine).purge_expired_sessions()
    if removed:
        logger.info("expired sessions removed: %d", removed)


@app.periodic(cron="41 2 * * *")
@app.task(name="trameo.ai_retention", queue="maintenance")
async def ai_retention(timestamp: int) -> None:
    """Removes chat messages older than the retention set by the administrator (ADR 0032)."""
    del timestamp
    from trameo.ai import AiService

    async with _engine() as engine:
        service = AiService(engine, None)
        removed = await service.purge((await service.settings()).retention_months)
    if removed:
        logger.info("AI chat messages past their retention removed: %d", removed)


@app.periodic(cron="* * * * *")
@app.task(
    name="trameo.semantic_index",
    queue="maintenance",
    lock="semantic_index",
    queueing_lock="semantic_index",
)
async def semantic_index(timestamp: int) -> None:
    """Embeds the pages changed since the last run, for semantic search (ADR 0033)."""
    del timestamp
    from trameo.ai import AiService, KeyBox
    from trameo.jobs.semantic import run_semantic_index

    settings = get_settings()
    box = KeyBox.from_settings(settings.master_key, settings.master_key_previous)
    async with _engine() as engine:
        report = await run_semantic_index(engine, AiService(engine, box))
    if report.pages or report.removed or report.error:
        logger.info(
            "semantic index: %d pages (%d chunks, %d tokens), %d chunks removed%s",
            report.pages,
            report.chunks,
            report.tokens,
            report.removed,
            f", stopped: {report.error}" if report.error else "",
        )


@app.periodic(cron="* * * * *")
@app.task(name="trameo.notifications_tick", queue="notifications", lock="notifications")
async def notifications_tick(timestamp: int) -> None:
    """Sends the notifications that became due: retries, ends of quiet hours, digests."""
    del timestamp
    await deliver_notifications()


@app.task(
    name="trameo.notifications_deliver",
    queue="notifications",
    lock="notifications",
    queueing_lock="notifications_deliver",
)
async def notifications_deliver() -> None:
    """Sends the notifications due now, asked for right after they are made (ADR 0043)."""
    await deliver_notifications()


@app.periodic(cron="13 4 * * *")
@app.task(name="trameo.notifications_purge", queue="maintenance")
async def notifications_purge(timestamp: int) -> None:
    """Removes the notifications older than 90 days (ADR 0043)."""
    del timestamp
    from trameo.jobs.notifications import build_notifications

    settings = get_settings()
    async with _engine() as engine:
        removed = await build_notifications(engine, settings).purge()
    if removed:
        logger.info("notifications past their retention removed: %d", removed)


@app.periodic(cron="23 4 * * *")
@app.task(name="trameo.automations_purge", queue="maintenance")
async def automations_purge(timestamp: int) -> None:
    """Removes the automation runs older than 90 days (ADR 0044)."""
    del timestamp
    from datetime import UTC, datetime

    from trameo.automations import purge_runs

    async with _engine() as engine:
        removed = await purge_runs(engine, datetime.now(UTC))
    if removed:
        logger.info("automation runs past their retention removed: %d", removed)


# Days a finished job stays in the queue's tables, to look into a recent failure.
FINISHED_JOBS_DAYS = 7


@app.periodic(cron="37 4 * * *")
@app.task(name="trameo.jobs_purge", queue="maintenance", pass_context=True)
async def jobs_purge(context: procrastinate.JobContext, timestamp: int) -> None:
    """Removes the jobs finished for a week, with their events (#805): two are added every
    minute, and nothing else ever deletes them."""
    del timestamp
    await context.app.job_manager.delete_old_jobs(
        nb_hours=FINISHED_JOBS_DAYS * 24,
        include_failed=True,
        include_cancelled=True,
        include_aborted=True,
    )


@app.periodic(cron="* * * * *")
@app.task(name="trameo.jobs_unblock", queue="maintenance", pass_context=True)
async def jobs_unblock(context: procrastinate.JobContext, timestamp: int) -> None:
    """Ends the jobs of a worker that was killed (#1212): they would stay running, and keep the
    next ones with the same lock waiting for ever. They are not started again, since one of them
    may be what killed the worker: the scheduled ones come back by themselves."""
    del timestamp
    manager = context.app.job_manager
    for job in await manager.get_stalled_jobs():
        logger.warning("job %s (%s) ended: its worker is gone", job.id, job.task_name)
        await manager.finish_job(job, procrastinate.jobs.Status.FAILED, delete_job=False)


async def deliver_notifications() -> None:
    from trameo.jobs.notifications import build_notifications
    from trameo.notifications.service import BATCH

    settings = get_settings()
    async with _engine() as engine:
        service = build_notifications(engine, settings)
        while True:
            report = await service.deliver_due()
            if report.sent or report.failed or report.retried or report.skipped:
                logger.info(
                    "notifications: %d sent, %d retried, %d failed, %d skipped%s",
                    report.sent,
                    report.retried,
                    report.failed,
                    report.skipped,
                    f" ({report.errors[0]})" if report.errors else "",
                )
            if report.taken < BATCH:
                break


@app.periodic(cron=get_settings().backup_cron)
@app.task(name="trameo.backup", queue="backup", queueing_lock="backup")
async def scheduled_backup(timestamp: int) -> None:
    """Scheduled backup, proven by a restore (ADR 0012)."""
    del timestamp
    await run_backup("scheduled")


@app.task(name="trameo.backup_now", queue="backup", queueing_lock="backup")
async def backup_now() -> None:
    """Backup started by an administrator."""
    await run_backup("manual")


@app.periodic(cron="47 * * * *")
@app.task(name="trameo.backup_check", queue="maintenance")
async def backup_check(timestamp: int) -> None:
    """Alerts if no proven backup is recent enough (worker stopped, failures…)."""
    del timestamp
    from trameo.backup import BackupService, settings_from_env

    await BackupService(settings_from_env()).check()


@app.task(name="trameo.export_workspace", queue="exports")
async def export_workspace(export_id: str) -> None:
    """Export of a workspace, a folder or a page (ADR 0029, 0064), asked from the interface."""
    from uuid import UUID

    from trameo.jobs.exports import WorkspaceExporter, run_export
    from trameo.transfer.exports import ExportJobs

    settings = get_settings()
    async with _engine() as engine:
        files = _files(engine)
        await run_export(
            ExportJobs(engine),
            WorkspaceExporter(engine, files),
            UUID(export_id),
            settings.exports_dir,
            settings.public_url,
            settings.default_locale,
        )


@app.periodic(cron="23 * * * *")
@app.task(name="trameo.exports_gc", queue="maintenance")
async def exports_gc(timestamp: int) -> None:
    """Deletes the export archives older than a day, and stalled exports."""
    del timestamp
    from trameo.jobs.exports import remove_archives
    from trameo.transfer.exports import ExportJobs

    settings = get_settings()
    async with _engine() as engine:
        jobs = ExportJobs(engine)
        await jobs.expire()
        keep = await jobs.live_ids()
    removed = await asyncio.to_thread(remove_archives, settings.exports_dir, keep)
    if removed:
        logger.info("export archives removed: %s", removed)


async def run_backup(kind: str) -> None:
    from trameo.backup import BackupBusy, BackupService, settings_from_env

    try:
        info = await BackupService(settings_from_env()).run(kind)
    except BackupBusy:
        logger.warning("backup skipped: another one is running")
        return
    logger.info("backup %s: %s", info.name, info.status)


async def collect_file_garbage() -> object:
    from trameo.documents import DocumentService
    from trameo.documents.covers import cover_ref_key
    from trameo.workspaces import WorkspaceService

    settings = get_settings()
    async with _engine() as engine:
        live = await DocumentService(engine).all_page_ids()
        # Covers (#15) are referenced under one key per workspace.
        # A deleted workspace keeps its files until it is erased (#42).
        workspaces = await WorkspaceService(engine).list_all(include_deleted=True)
        live += [cover_ref_key(w.id) for w in workspaces]
        files = _files(engine)
        return await files.collect_garbage(live, grace=timedelta(days=settings.files_grace_days))


async def ensure_schema() -> None:
    """Installs the procrastinate schema if it is missing (first start)."""
    conninfo = get_settings().database_url_sync
    async with await AsyncConnection.connect(conninfo, row_factory=tuple_row) as conn:
        cur = await conn.execute("SELECT to_regclass('procrastinate_jobs') IS NOT NULL")
        row = await cur.fetchone()
        if row is not None and row[0]:
            return
    async with app.open_async():
        await app.schema_manager.apply_schema_async()
    logger.info("procrastinate schema installed")
