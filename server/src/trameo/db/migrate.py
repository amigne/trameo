"""Application des migrations Alembic, avec un verrou pour qu'une seule instance migre."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# Identifiant arbitraire du verrou consultatif PostgreSQL réservé aux migrations.
MIGRATION_LOCK_ID = 7_301_000_001

# The revisions written before the first release were squashed into `0001_initial`
# (2026-12-02): first 0001 to 0008 into a 0001, then that 0001 and 0002. A database (or a
# restored backup) at one of those heads is taken over: at 0002 it has exactly the schema
# of `0001_initial`; at 0008 or the first squashed 0001 it lacks what 0002 added, which is
# applied here as 0002 did. Older intermediate revisions cannot be upgraded any more.
# Later revisions never reuse these ids (the next one is `0002_generation`).
INITIAL = "0001_initial"
SQUASHED_HEADS = {"0002": INITIAL}
BEFORE_OWNERSHIP = {"0008", "0001"}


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
    """Moves a database at the head of squashed revisions to `0001_initial`."""
    if not conn.execute(text("SELECT to_regclass('public.alembic_version') IS NOT NULL")).scalar():
        return
    current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    if current in BEFORE_OWNERSHIP:
        # What revision 0002 (page ownership, granted file citations) did.
        conn.execute(
            text(
                """
                CREATE TABLE page_owners (
                  page_id uuid CONSTRAINT pk_page_owners PRIMARY KEY, workspace_id uuid
                );
                CREATE INDEX ix_page_owners_workspace_id ON page_owners (workspace_id);
                INSERT INTO page_owners (page_id, workspace_id) SELECT id, workspace_id FROM pages;
                ALTER TABLE attachment_refs ADD COLUMN granted boolean DEFAULT false NOT NULL;
                """
            )
        )
        current = "0002"
    if current in SQUASHED_HEADS:
        conn.execute(
            text("UPDATE alembic_version SET version_num = :new"),
            {"new": SQUASHED_HEADS[current]},
        )
