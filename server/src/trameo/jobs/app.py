"""Application procrastinate partagée par `api` (qui publie) et `worker` (qui exécute)."""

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
    """Tâche témoin : prouve que le worker tourne. Remplacée plus tard par les vraies tâches."""
    logger.info("worker en vie (tick %s)", timestamp)


@app.periodic(cron="17 * * * *")
@app.task(name="trameo.files_gc", queue="maintenance")
async def files_gc(timestamp: int) -> None:
    """Ménage des fichiers joints qu'aucune page ne contient plus (ADR 0008)."""
    del timestamp
    report = await collect_file_garbage()
    logger.info("ménage des fichiers joints : %s", report)


@app.periodic(cron=get_settings().backup_cron)
@app.task(name="trameo.backup", queue="backup", queueing_lock="backup")
async def scheduled_backup(timestamp: int) -> None:
    """Sauvegarde planifiée, prouvée par une restauration (ADR 0012)."""
    del timestamp
    await run_backup("scheduled")


@app.task(name="trameo.backup_now", queue="backup", queueing_lock="backup")
async def backup_now() -> None:
    """Sauvegarde lancée par un administrateur."""
    await run_backup("manual")


@app.periodic(cron="47 * * * *")
@app.task(name="trameo.backup_check", queue="maintenance")
async def backup_check(timestamp: int) -> None:
    """Alerte si aucune sauvegarde prouvée n'est assez récente (worker arrêté, échecs…)."""
    del timestamp
    from trameo.backup import BackupService, settings_from_env

    await BackupService(settings_from_env()).check()


async def run_backup(kind: str) -> None:
    from trameo.backup import BackupBusy, BackupService, settings_from_env

    try:
        info = await BackupService(settings_from_env()).run(kind)
    except BackupBusy:
        logger.warning("sauvegarde ignorée : une autre est en cours")
        return
    logger.info("sauvegarde %s : %s", info.name, info.status)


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
        live += [cover_ref_key(w.id) for w in await WorkspaceService(engine).list_all()]
        files = FileService(engine, LocalStorage(settings.files_dir), settings.max_upload_bytes)
        return await files.collect_garbage(live, grace=timedelta(days=settings.files_grace_days))


async def ensure_schema() -> None:
    """Installe le schéma de procrastinate s'il est absent (premier démarrage)."""
    conninfo = get_settings().database_url_sync
    async with await AsyncConnection.connect(conninfo, row_factory=tuple_row) as conn:
        cur = await conn.execute("SELECT to_regclass('procrastinate_jobs') IS NOT NULL")
        row = await cur.fetchone()
        if row is not None and row[0]:
            return
    async with app.open_async():
        await app.schema_manager.apply_schema_async()
    logger.info("schéma procrastinate installé")
