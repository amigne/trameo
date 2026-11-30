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


async def collect_file_garbage() -> object:
    from trameo.db.engine import lifespan_engine
    from trameo.documents import DocumentService
    from trameo.files import FileService, LocalStorage

    settings = get_settings()
    async with lifespan_engine(str(settings.database_url)) as engine:
        live = await DocumentService(engine).all_page_ids()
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
