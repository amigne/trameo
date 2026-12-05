import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.db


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
    from trameo.db.migrate import upgrade_head
    from trameo.jobs.app import ensure_schema

    # A second run must break nothing.
    upgrade_head(migrated)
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
    assert version == "0008_deleted_workspaces"
    assert {"unaccent", "pg_trgm"} <= extensions
    assert jobs_table
    assert server.startswith("19")


@pytest.mark.parametrize("old", ["0008", "0001", "0002"])
async def test_database_at_old_revisions_is_upgraded(migrated: str, old: str) -> None:
    from trameo.db.migrate import upgrade_head

    # A database (or a restored backup) at a head of the squashed revisions: before 0002
    # it has no page ownership nor granted citations yet.
    engine = create_async_engine(migrated)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE alembic_version SET version_num = :old"), {"old": old})
        # None of the squashed heads had the restore generation (revision 0002_generation).
        generation = (await conn.execute(text("SELECT generation FROM instance"))).scalar_one()
        await conn.execute(text("ALTER TABLE instance DROP COLUMN generation"))
        # Nor the search index (revision 0003_search).
        for statement in (
            "DROP INDEX ix_pages_title_trgm",
            "DROP TABLE page_search",
            "DROP FUNCTION trameo_fold(text)",
            "DROP TEXT SEARCH CONFIGURATION trameo_fr",
            # Nor the error codes of imports (revision 0004_import_error_code).
            "ALTER TABLE import_jobs DROP COLUMN error_code",
            "ALTER TABLE import_jobs DROP COLUMN error_params",
            # Nor the workspace exports (revision 0006_export_jobs).
            "DROP TABLE export_jobs",
            # Nor the disabled accounts (revision 0007_disabled_accounts).
            "ALTER TABLE users DROP COLUMN disabled_at",
            # Nor the deleted workspaces (revision 0008_deleted_workspaces).
            "ALTER TABLE workspaces DROP COLUMN deleted_by",
            "ALTER TABLE workspaces DROP COLUMN deleted_at",
        ):
            await conn.execute(text(statement))
        if old != "0002":
            await conn.execute(text("DROP TABLE page_owners"))
            await conn.execute(text("ALTER TABLE attachment_refs DROP COLUMN granted"))
    upgrade_head(migrated)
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
    assert (version, owners, granted, search) == ("0008_deleted_workspaces", True, 1, True)
