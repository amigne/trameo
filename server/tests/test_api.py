import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests.conftest import Account

pytestmark = pytest.mark.db

# The last revision; the tests below rewind a database past what it adds.
HEAD = "0020_version_0_6_0"
# What 0020_version_0_6_0 adds, undone: as 0019_reading_list left it.
AFTER_0019 = (
    "ALTER TABLE export_jobs DROP COLUMN subpages",
    "ALTER TABLE export_jobs DROP COLUMN page_id",
    "DROP TABLE page_translations",
    "ALTER TABLE workspaces DROP COLUMN default_page_width",
    "ALTER TABLE attachment_history_refs DROP COLUMN granted",
    "ALTER TABLE workspaces DROP COLUMN erasing_at",
)
# What 0019_reading_list adds, undone: as 0018_automation_buttons left it (`api_tokens` keeps
# its wider check, which the migration replaces).
AFTER_0018 = (*AFTER_0019, "ALTER TABLE pages DROP COLUMN saved_at")
# What 0010_ai_guidelines to 0018_automation_buttons add, undone: as 0009_page_in_trash
# left it.
AFTER_0009 = (
    *AFTER_0018,
    "DROP TABLE automation_buttons",
    "ALTER TABLE ai_conversations DROP COLUMN local_only",
    "DROP TABLE cleanup_dismissals",
    "DROP TABLE automation_managers",
    "ALTER TABLE workspaces DROP COLUMN home_page_id",
    "ALTER TABLE ai_usage DROP COLUMN cost",
    "ALTER TABLE ai_keys DROP COLUMN quota_amount",
    "ALTER TABLE pages DROP COLUMN ai_access",
    "ALTER TABLE api_tokens DROP COLUMN oauth_client_id",
    "ALTER TABLE api_tokens DROP COLUMN refresh_hash",
    "ALTER TABLE api_tokens DROP COLUMN previous_refresh_hash",
    "ALTER TABLE api_tokens DROP COLUMN refresh_expires_at",
    "DROP TABLE oauth_codes",
    "DROP TABLE oauth_clients",
    "ALTER TABLE ai_workspace_settings DROP COLUMN guidelines_page_id",
)
# What 0009_page_in_trash adds, undone: as 0008_scratchpad_and_links left it.
AFTER_0008 = (*AFTER_0009, "ALTER TABLE pages DROP COLUMN in_trash")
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


RELEASED = {
    # Revision: what came after it, undone (the release that shipped it).
    "0004_comments_and_ai": (*AFTER_0005, *AFTER_0004),  # 0.1.0
    "0005_history_and_activity": AFTER_0005,  # 0.1.1
    "0006_tokens_and_settings": AFTER_0006,  # 0.1.2, 0.1.3
    "0007_notifications_automations": AFTER_0007,  # 0.2.0, 0.2.1
    "0008_scratchpad_and_links": AFTER_0008,  # 0.3.0, 0.3.1
    "0009_page_in_trash": AFTER_0009,  # 0.3.5
    "0017_conversation_local_only": (  # 0.4.1, 0.4.2
        *AFTER_0018,
        "DROP TABLE automation_buttons",
    ),
    "0018_automation_buttons": AFTER_0018,  # 0.4.3
    "0019_reading_list": AFTER_0019,  # 0.5.0, 0.5.1
}


async def _rewind(engine: AsyncEngine, revision: str, statements: tuple[str, ...]) -> None:
    """The database as `revision` left it. The search indexer of an earlier test may still
    be writing (it locks `page_search`, then `pages`): PostgreSQL then aborts the rewind on
    a deadlock, which is tried again."""
    for attempt in range(3):
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("UPDATE alembic_version SET version_num = :r"), {"r": revision}
                )
                for statement in statements:
                    await conn.execute(text(statement))
            return
        except DBAPIError as exc:
            if "deadlock" not in str(exc) or attempt == 2:
                raise


async def _revision(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        return str(
            (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        )


@pytest.mark.parametrize("revision", list(RELEASED))
async def test_database_at_a_released_revision_is_upgraded(migrated: str, revision: str) -> None:
    engine = create_async_engine(migrated)
    await _rewind(engine, revision, RELEASED[revision])
    await _upgrade(migrated)
    version = await _revision(engine)
    await engine.dispose()
    assert version == HEAD


@pytest.mark.parametrize("revision", ["0009_page_links", "0002", "0099_from_the_future"])
async def test_an_unknown_revision_is_refused(migrated: str, revision: str) -> None:
    """#560: a pre-release revision squashed since, or one of a newer version, is refused
    before anything changes, with what to do."""
    from trameo.db.migrate import UnknownRevision

    engine = create_async_engine(migrated)
    await _rewind(engine, revision, ())
    try:
        with pytest.raises(UnknownRevision, match=r"upgraded with Trameo 0\.3\.0 first"):
            await _upgrade(migrated)
        assert await _revision(engine) == revision
    finally:
        await _rewind(engine, HEAD, ())
        await engine.dispose()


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
