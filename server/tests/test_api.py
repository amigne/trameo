import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import Account

pytestmark = pytest.mark.db

# The last revision; the tests below rewind a database past what it adds.
HEAD = "0009_page_in_trash"
# What 0009_page_in_trash adds, undone: as 0008_scratchpad_and_links left it.
AFTER_0008 = ("ALTER TABLE pages DROP COLUMN in_trash",)
# What 0008_scratchpad_and_links adds, undone: as 0007_notifications_automations left it.
AFTER_0007 = (
    *AFTER_0008,
    "DROP TABLE page_link_origins",
    "DROP TABLE page_links",
    "DROP INDEX ix_pages_scratchpad_at",
    "ALTER TABLE pages DROP COLUMN scratchpad_at",
)
# What 0007_notifications_automations adds, undone: as 0006_tokens_and_settings left it.
AFTER_0006 = (
    *AFTER_0007,
    "DROP TABLE extension_events",
    "DROP TABLE extension_modules",
    "ALTER TABLE ai_workspace_settings DROP COLUMN mcp_servers",
    "DROP TABLE ai_mcp_servers",
    "DROP INDEX ix_pages_review_at",
    "ALTER TABLE pages DROP COLUMN review_at, DROP COLUMN review_owner",
    "DROP TABLE page_watches",
    "DROP TABLE automation_cursor",
    "ALTER TABLE doc_updates DROP COLUMN changes, DROP COLUMN automation_run_id",
    "ALTER TABLE doc_updates DROP COLUMN automation_id",
    "DROP TABLE automation_holds",
    "DROP TABLE automation_runs",
    "DROP TABLE automations",
    "DROP TABLE notification_settings",
    "DROP TABLE notification_deliveries",
    "DROP TABLE notification_preferences",
    "DROP TABLE notification_channels",
    "ALTER TABLE notifications DROP CONSTRAINT uq_notifications_user_id",
    "DROP INDEX ix_notifications_dedup_key",
    "DROP INDEX ix_notifications_page_id",
    "ALTER TABLE notifications ADD COLUMN kind varchar(16) NOT NULL DEFAULT 'mention', "
    "ADD COLUMN thread_id varchar(64), ADD COLUMN comment_id varchar(64), "
    "DROP COLUMN event_type, DROP COLUMN severity, DROP COLUMN payload, "
    "DROP COLUMN group_key, DROP COLUMN dedup_key, DROP COLUMN count, "
    "DROP COLUMN in_bell, DROP COLUMN updated_at",
    "ALTER TABLE notifications ADD CONSTRAINT uq_notifications_user_id "
    "UNIQUE (user_id, comment_id)",
    "CREATE INDEX ix_notifications_comment_id ON notifications (comment_id)",
)
# What 0006_tokens_and_settings (and later) add, undone: as 0005_history_and_activity left it.
AFTER_0005 = (
    *AFTER_0006,
    "DROP TABLE synced_orphans",
    "ALTER TABLE pages ALTER COLUMN icon TYPE varchar(32)",
    "DROP TABLE instance_settings",
    "DROP TABLE api_tokens",
)
AFTER_0004 = (
    "ALTER TABLE users DROP COLUMN temporary_password_until",
    "ALTER TABLE export_jobs DROP COLUMN format",
    "DROP TABLE attachment_history_refs",
    "DROP INDEX ix_doc_updates_touched",
    "ALTER TABLE doc_updates DROP COLUMN touched",
    "ALTER TABLE doc_updates DROP COLUMN author_id",
)


async def _upgrade(database_url: str) -> None:
    """Migrates the test database in a thread (#280).

    Alembic is synchronous. Called on the event loop, it would freeze the background tasks
    of the session's application (the search indexer of an earlier test…) while their open
    transactions hold locks the migration waits for: a deadlock PostgreSQL cannot see, and
    the suite hangs.
    """
    from trameo.db.migrate import upgrade_head

    await asyncio.to_thread(upgrade_head, database_url)


async def test_healthz(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_readyz_when_the_database_answers(client: httpx.AsyncClient) -> None:
    response = await client.get("/readyz")
    assert response.status_code == 200


async def test_instance_has_a_stable_id(client: httpx.AsyncClient) -> None:
    first = (await client.get("/api/v1/instance")).json()
    second = (await client.get("/api/v1/instance")).json()
    assert first["name"] == "Trameo"
    assert first["instance_id"] == second["instance_id"]


async def test_openapi_is_served_under_api_v1(client: httpx.AsyncClient) -> None:
    spec = (await client.get("/api/v1/openapi.json")).json()
    assert "/api/v1/instance" in spec["paths"]


async def test_migrations_are_idempotent_with_extensions(migrated: str) -> None:
    from trameo.jobs.app import ensure_schema

    # A second run must break nothing.
    await _upgrade(migrated)
    await ensure_schema()
    engine = create_async_engine(migrated)
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        extensions = set(
            (await conn.execute(text("SELECT extname FROM pg_extension"))).scalars().all()
        )
        jobs_table = (
            await conn.execute(text("SELECT to_regclass('procrastinate_jobs') IS NOT NULL"))
        ).scalar_one()
        server = (await conn.execute(text("SHOW server_version"))).scalar_one()
    await engine.dispose()
    assert version == HEAD
    assert {"unaccent", "pg_trgm", "vector"} <= extensions
    assert jobs_table
    assert server.startswith("19")


@pytest.mark.parametrize("old", ["0008", "0001", "0002"])
async def test_database_at_old_revisions_is_upgraded(migrated: str, old: str) -> None:
    # A database (or a restored backup) at a head of the squashed revisions: before 0002
    # it has no page ownership nor granted citations yet.
    engine = create_async_engine(migrated)

    async def rewind() -> object:
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE alembic_version SET version_num = :old"), {"old": old})
            # None of the squashed heads had the restore generation (revision 0002_generation).
            generation = (await conn.execute(text("SELECT generation FROM instance"))).scalar_one()
            await conn.execute(text("ALTER TABLE instance DROP COLUMN generation"))
            # Nor what 0004_comments_and_ai adds (first: its embeddings depend on the
            # search configuration),
            for statement in (
                # nor what came after it,
                *AFTER_0005,
                *AFTER_0004,
                "DROP TABLE page_embeddings",
                "DROP TABLE page_embedding_sources",
                "DROP TABLE ai_usage",
                "DROP TABLE ai_messages",
                "DROP TABLE ai_conversations",
                "DROP TABLE ai_keys",
                "DROP TABLE ai_workspace_settings",
                "DROP TABLE ai_settings",
                "DROP TABLE notifications",
                "DROP TABLE comment_index",
                # nor what 0003_search_and_admin adds: the search index,
                "DROP INDEX ix_pages_title_trgm",
                "DROP TABLE page_search",
                "DROP FUNCTION trameo_fold(text)",
                "DROP TEXT SEARCH CONFIGURATION trameo_fr",
                # the error codes of imports,
                "ALTER TABLE import_jobs DROP COLUMN error_code",
                "ALTER TABLE import_jobs DROP COLUMN error_params",
                # the workspace exports,
                "DROP TABLE export_jobs",
                # the disabled accounts,
                "ALTER TABLE users DROP COLUMN disabled_at",
                # and the deleted workspaces.
                "ALTER TABLE workspaces DROP COLUMN deleted_by",
                "ALTER TABLE workspaces DROP COLUMN deleted_at",
            ):
                await conn.execute(text(statement))
            if old != "0002":
                await conn.execute(text("DROP TABLE page_owners"))
                await conn.execute(text("ALTER TABLE attachment_refs DROP COLUMN granted"))
        return generation

    # The search indexer of an earlier test may still be writing (it locks `page_search`,
    # then `pages`): PostgreSQL then aborts the rewind on a deadlock, which is tried again.
    for attempt in range(3):
        try:
            generation = await rewind()
            break
        except DBAPIError as exc:
            if "deadlock" not in str(exc) or attempt == 2:
                raise
    await _upgrade(migrated)
    async with engine.begin() as conn:
        # The other tests (and the shared test server) keep the generation they know.
        await conn.execute(text("UPDATE instance SET generation = :g"), {"g": generation})
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        owners = (
            await conn.execute(text("SELECT to_regclass('page_owners') IS NOT NULL"))
        ).scalar_one()
        granted = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'attachment_refs' AND column_name = 'granted'"
                )
            )
        ).scalar_one()
        search = (
            await conn.execute(text("SELECT to_regclass('page_search') IS NOT NULL"))
        ).scalar_one()
    await engine.dispose()
    assert (version, owners, granted, search) == (HEAD, True, 1, True)


async def test_database_at_squashed_search_and_admin_head_is_taken_over(migrated: str) -> None:
    # A database at 0008_deleted_workspaces, the last of the revisions squashed into
    # 0003_search_and_admin, already has its whole schema: it only changes revision.
    engine = create_async_engine(migrated)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE alembic_version SET version_num = '0008_deleted_workspaces'")
        )
        for statement in AFTER_0005:
            await conn.execute(text(statement))
        # The squashed revisions did not have what 0004_comments_and_ai adds.
        for table in (
            "page_embeddings",
            "page_embedding_sources",
            "ai_usage",
            "ai_messages",
            "ai_conversations",
            "ai_keys",
            "ai_workspace_settings",
            "ai_settings",
            "notifications",
            "comment_index",
        ):
            await conn.execute(text(f"DROP TABLE {table}"))
        for statement in AFTER_0004:
            await conn.execute(text(statement))
    await _upgrade(migrated)
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    await engine.dispose()
    assert version == HEAD


async def test_database_at_squashed_comments_and_ai_head_is_taken_over(migrated: str) -> None:
    # A database at 0007_semantic, the last of the revisions squashed into
    # 0004_comments_and_ai, already has its whole schema: it only changes revision.
    engine = create_async_engine(migrated)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE alembic_version SET version_num = '0007_semantic'"))
        for statement in (*AFTER_0005, *AFTER_0004):
            await conn.execute(text(statement))
    await _upgrade(migrated)
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    await engine.dispose()
    assert version == HEAD


async def test_database_at_squashed_history_and_activity_head_is_taken_over(
    migrated: str,
) -> None:
    # A database at 0008_activity, the last of the revisions squashed into
    # 0005_history_and_activity, already has its whole schema: it only changes revision.
    engine = create_async_engine(migrated)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE alembic_version SET version_num = '0008_activity'"))
        for statement in AFTER_0005:
            await conn.execute(text(statement))
    await _upgrade(migrated)
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    await engine.dispose()
    assert version == HEAD


async def test_database_at_squashed_tokens_and_settings_head_is_taken_over(
    migrated: str,
) -> None:
    # A database at 0009_synced_orphans, the last of the revisions squashed into
    # 0006_tokens_and_settings, already has its whole schema: it only changes revision.
    engine = create_async_engine(migrated)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE alembic_version SET version_num = '0009_synced_orphans'"))
        for statement in AFTER_0006:
            await conn.execute(text(statement))
    await _upgrade(migrated)
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    await engine.dispose()
    assert version == HEAD


async def test_database_at_squashed_notifications_automations_head_is_taken_over(
    migrated: str,
) -> None:
    # A database at 0014_extension_modules, the last of the revisions squashed into
    # 0007_notifications_automations, already has its whole schema: it only changes revision.
    engine = create_async_engine(migrated)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE alembic_version SET version_num = '0014_extension_modules'")
        )
        for statement in AFTER_0007:
            await conn.execute(text(statement))
    await _upgrade(migrated)
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    await engine.dispose()
    assert version == HEAD


async def test_instance_version_only_for_signed_in_accounts(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """#210, #236: nothing that gives the exact version before signing in."""
    from trameo import __version__

    anonymous = (await client.get("/api/v1/instance")).json()
    assert anonymous["name"] == "Trameo"
    assert anonymous["version"] is None
    assert anonymous["build"] is None
    assert anonymous["releases"] is None
    signed_in = (await client.get("/api/v1/instance", headers=alice.headers)).json()
    assert signed_in["version"] == __version__
    assert set(signed_in["build"]) == {"commit", "release", "date"}
    assert signed_in["releases"][0] == {"version": "0.1.0", "day": "2026-12-07"}


async def test_semantic_search_records_usage_only_on_a_readable_workspace(
    client: httpx.AsyncClient,
    alice: Account,
    admin: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#210: a workspace the person is not a member of is never charged."""
    from trameo.api import ai_context

    seen: list[object] = []

    async def question(services: object, user: object, workspace_id: object, *args: object) -> None:
        seen.append(workspace_id)

    monkeypatch.setattr(ai_context, "question", question)
    for workspace in (admin.workspace_id, alice.workspace_id):
        response = await client.get(
            "/api/v1/search/semantic",
            params={"q": "test", "workspace_id": workspace},
            headers=alice.headers,
        )
        assert response.status_code == 200, response.text
    assert seen == [None, uuid.UUID(alice.workspace_id)]
