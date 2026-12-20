"""Running the Alembic migrations, with a lock so that only one instance migrates."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# Arbitrary id of the PostgreSQL advisory lock reserved for migrations.
MIGRATION_LOCK_ID = 7_301_000_001

# The revisions written before the first release were squashed into `0001_initial`
# (2026-12-02): first 0001 to 0008 into a 0001, then that 0001 and 0002. A database (or a
# restored backup) at one of those heads is taken over: at 0002 it has exactly the schema
# of `0001_initial`; at 0008 or the first squashed 0001 it lacks what 0002 added, which is
# applied here as 0002 did. Older intermediate revisions cannot be upgraded any more.
# Later revisions never reuse these ids (the next one is `0002_generation`).
#
# On 2026-12-05, before they reached a production server, 0003_search to
# 0008_deleted_workspaces were squashed into `0003_search_and_admin`: a database at
# 0008_deleted_workspaces has exactly its schema. The intermediate ones cannot be upgraded.
#
# On 2026-12-07, likewise, 0004_comments to 0007_semantic were squashed into
# `0004_comments_and_ai`: a database at 0007_semantic has exactly its schema.
#
# On 2026-12-09, before release 0.1.1, 0005_temporary_passwords to 0008_activity were
# squashed into `0005_history_and_activity`: a database at 0008_activity has exactly its
# schema. 0004_comments_and_ai is in production and is never squashed again.
#
# On 2026-12-11, before release 0.1.2, 0006_personal_tokens to 0009_synced_orphans were
# squashed into `0006_tokens_and_settings`: a database at 0009_synced_orphans has exactly
# its schema. 0005_history_and_activity shipped with 0.1.1 and is never squashed again.
#
# On 2026-12-14, before release 0.2.0, 0007_notifications to 0014_extension_modules were
# squashed into `0007_notifications_automations`: a database at 0014_extension_modules has
# exactly its schema. 0006_tokens_and_settings shipped with 0.1.2 and is never squashed again.
#
# On 2026-12-20, before release 0.3.0, 0008_scratchpad and 0009_page_links were squashed
# into `0008_scratchpad_and_links`: a database at 0009_page_links has exactly its schema.
# 0007_notifications_automations shipped with 0.2.0 and is never squashed again.
INITIAL = "0001_initial"
SEARCH_AND_ADMIN = "0003_search_and_admin"
COMMENTS_AND_AI = "0004_comments_and_ai"
HISTORY_AND_ACTIVITY = "0005_history_and_activity"
TOKENS_AND_SETTINGS = "0006_tokens_and_settings"
NOTIFICATIONS_AUTOMATIONS = "0007_notifications_automations"
SCRATCHPAD_AND_LINKS = "0008_scratchpad_and_links"
SQUASHED_HEADS = {
    "0002": INITIAL,
    "0008_deleted_workspaces": SEARCH_AND_ADMIN,
    "0007_semantic": COMMENTS_AND_AI,
    "0008_activity": HISTORY_AND_ACTIVITY,
    "0009_synced_orphans": TOKENS_AND_SETTINGS,
    "0014_extension_modules": NOTIFICATIONS_AUTOMATIONS,
    "0009_page_links": SCRATCHPAD_AND_LINKS,
}
BEFORE_OWNERSHIP = {"0008", "0001"}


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
    """Moves a database at the head of squashed revisions to the revision replacing them."""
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
