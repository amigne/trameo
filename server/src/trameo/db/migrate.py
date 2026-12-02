"""Application des migrations Alembic, avec un verrou pour qu'une seule instance migre."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# Identifiant arbitraire du verrou consultatif PostgreSQL réservé aux migrations.
MIGRATION_LOCK_ID = 7_301_000_001

# Revisions 0001 to 0008 were squashed into 0001 before any release (2026-12-02). A
# database (or a backup restored) at the old head has exactly the schema of the new 0001:
# it is stamped so. Older intermediate revisions cannot be upgraded any more.
SQUASHED_HEADS = {"0008": "0001"}


def alembic_config(database_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return cfg


def upgrade_head(database_url: str) -> None:
    """Migre la base jusqu'à la dernière révision.

    Alembic tourne en mode synchrone ; on passe par psycopg pour prendre le verrou.
    """
    sync_url = database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    engine = create_engine(sync_url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:id)"), {"id": MIGRATION_LOCK_ID})
            try:
                _stamp_squashed(conn)
                cfg = alembic_config(sync_url)
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                conn.commit()
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": MIGRATION_LOCK_ID})
                conn.commit()
    finally:
        engine.dispose()


def _stamp_squashed(conn: Connection) -> None:
    """Moves a database at the head of the squashed revisions to the new revision."""
    if not conn.execute(text("SELECT to_regclass('public.alembic_version') IS NOT NULL")).scalar():
        return
    current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    if current in SQUASHED_HEADS:
        conn.execute(
            text("UPDATE alembic_version SET version_num = :new"),
            {"new": SQUASHED_HEADS[current]},
        )
