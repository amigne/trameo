"""procrastinate application shared by `api` (which publishes) and `worker` (which runs)."""

import asyncio
import logging
from datetime import timedelta

import procrastinate
from psycopg import AsyncConnection
from psycopg.rows import tuple_row

from trameo.core.config import get_settings

logger = logging.getLogger(__name__)

app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=get_settings().database_url_sync),
)


@app.periodic(cron="*/5 * * * *")
@app.task(name="trameo.heartbeat", queue="maintenance")
async def heartbeat(timestamp: int) -> None:
    """Witness job: proves the worker runs. Replaced later by the real jobs."""
    logger.info("worker alive (tick %s)", timestamp)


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
    from trameo.db.engine import lifespan_engine
    from trameo.files import FileService, LocalStorage
    from trameo.jobs.workspaces import erase_deleted_workspaces

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
        files = FileService(engine, LocalStorage(settings.files_dir), settings.max_upload_bytes)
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
    from trameo.db.engine import lifespan_engine
    from trameo.identity import IdentityService

    async with lifespan_engine(str(get_settings().database_url)) as engine:
        removed = await IdentityService(engine).purge_expired_sessions()
    if removed:
        logger.info("expired sessions removed: %d", removed)


@app.periodic(cron="41 2 * * *")
@app.task(name="trameo.ai_retention", queue="maintenance")
async def ai_retention(timestamp: int) -> None:
    """Removes chat messages older than the retention set by the administrator (ADR 0032)."""
    del timestamp
    from trameo.ai import AiService
    from trameo.db.engine import lifespan_engine

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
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
    from trameo.db.engine import lifespan_engine
    from trameo.jobs.semantic import run_semantic_index

    settings = get_settings()
    box = KeyBox.from_settings(settings.master_key, settings.master_key_previous)
    async with lifespan_engine(str(settings.database_url)) as engine:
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
    """Sends the notifications due now, asked for right after they are made (ADR 0037)."""
    await deliver_notifications()


@app.periodic(cron="13 4 * * *")
@app.task(name="trameo.notifications_purge", queue="maintenance")
async def notifications_purge(timestamp: int) -> None:
    """Removes the notifications older than 90 days (ADR 0037)."""
    del timestamp
    from trameo.db.engine import lifespan_engine
    from trameo.jobs.notifications import build_notifications

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
        removed = await build_notifications(engine, settings).purge()
    if removed:
        logger.info("notifications past their retention removed: %d", removed)


@app.periodic(cron="23 4 * * *")
@app.task(name="trameo.automations_purge", queue="maintenance")
async def automations_purge(timestamp: int) -> None:
    """Removes the automation runs older than 90 days (ADR 0038)."""
    del timestamp
    from datetime import UTC, datetime

    from trameo.automations import purge_runs
    from trameo.db.engine import lifespan_engine

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
        removed = await purge_runs(engine, datetime.now(UTC))
    if removed:
        logger.info("automation runs past their retention removed: %d", removed)


async def deliver_notifications() -> None:
    from trameo.db.engine import lifespan_engine
    from trameo.jobs.notifications import build_notifications
    from trameo.notifications.service import BATCH

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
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
    """Markdown export of a workspace (#12, ADR 0029), asked from the interface."""
    from uuid import UUID

    from trameo.db.engine import lifespan_engine
    from trameo.files import FileService, LocalStorage
    from trameo.jobs.exports import WorkspaceExporter, run_export
    from trameo.transfer.exports import ExportJobs

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
        files = FileService(engine, LocalStorage(settings.files_dir), settings.max_upload_bytes)
        await run_export(
            ExportJobs(engine),
            WorkspaceExporter(engine, files),
            UUID(export_id),
            settings.exports_dir,
        )


@app.periodic(cron="23 * * * *")
@app.task(name="trameo.exports_gc", queue="maintenance")
async def exports_gc(timestamp: int) -> None:
    """Deletes the export archives older than a day, and stalled exports."""
    del timestamp
    from trameo.db.engine import lifespan_engine
    from trameo.jobs.exports import remove_archives
    from trameo.transfer.exports import ExportJobs

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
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
    from trameo.db.engine import lifespan_engine
    from trameo.documents import DocumentService
    from trameo.documents.covers import cover_ref_key
    from trameo.files import FileService, LocalStorage
    from trameo.workspaces import WorkspaceService

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
        live = await DocumentService(engine).all_page_ids()
        # Covers (#15) are referenced under one key per workspace.
        # A deleted workspace keeps its files until it is erased (#42).
        workspaces = await WorkspaceService(engine).list_all(include_deleted=True)
        live += [cover_ref_key(w.id) for w in workspaces]
        files = FileService(engine, LocalStorage(settings.files_dir), settings.max_upload_bytes)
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
