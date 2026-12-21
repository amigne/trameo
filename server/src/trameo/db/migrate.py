"""Running the Alembic migrations, with a lock so that only one instance migrates."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.script.revision import ResolutionError
from alembic.util import CommandError
from sqlalchemy import Connection, create_engine, text

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# Arbitrary id of the PostgreSQL advisory lock reserved for migrations.
MIGRATION_LOCK_ID = 7_301_000_001


def include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object | None
) -> bool:
    """What `--autogenerate` compares (#578). Tables and indexes that exist only in the
    database, made by migrations in SQL (`page_links`, `page_search`, trigram indexes…) or
    by procrastinate, are not in the models: they are left out instead of dropped."""
    del obj, name, type_
    return not (reflected and compare_to is None)


class UnknownRevision(RuntimeError):
    """The database is at a revision this version does not know (#560): one of the
    revisions squashed before a release, or one of a newer version."""


def alembic_config(database_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return cfg


def upgrade_head(database_url: str) -> None:
    """Migrates the database to the latest revision.

    Alembic runs synchronously; psycopg is used to take the lock.
    """
    sync_url = database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    engine = create_engine(sync_url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:id)"), {"id": MIGRATION_LOCK_ID})
            try:
                cfg = alembic_config(sync_url)
                _check_known(conn, cfg)
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                conn.commit()
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": MIGRATION_LOCK_ID})
                conn.commit()
    finally:
        engine.dispose()


def _check_known(conn: Connection, cfg: Config) -> None:
    """Refuses, before changing anything, a database at a revision this version does not
    know. The revisions written before each release were squashed; a database still at one
    of them (from a pre-release) was taken over until 0.3.0."""
    if not conn.execute(text("SELECT to_regclass('public.alembic_version') IS NOT NULL")).scalar():
        return
    current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    if current is None:
        return
    # The exact id: Alembic also takes a prefix (the pre-release head `0002` would match
    # `0002_restore_generation`).
    try:
        found = ScriptDirectory.from_config(cfg).get_revision(current)
    except CommandError, ResolutionError:
        found = None
    known = found is not None and found.revision == current
    if not known:
        raise UnknownRevision(
            f"The database is at revision {current}, which this version of Trameo does not "
            "know. A database of a Trameo pre-release must be upgraded with Trameo 0.3.0 "
            "first; a database of a newer Trameo needs that version."
        )
