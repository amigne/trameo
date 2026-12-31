"""Configuration bounds, Alembic autogenerate, search patterns, channel tests (#578)."""

import re
from typing import Any
from uuid import UUID

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy import CheckConstraint, Connection, inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import Account
from trameo.api.v1 import notifications
from trameo.automations.service import LEASE
from trameo.core.config import Settings
from trameo.db.migrate import include_object
from trameo.db.models import Base
from trameo.search.service import SearchService

URL = "postgresql+asyncpg://u:p@localhost/db"


def _settings(**values: Any) -> Settings:
    return Settings(database_url=URL, **values)


@pytest.mark.parametrize(
    "values",
    [
        {"automation_max_seconds": int(LEASE.total_seconds())},
        {"smtp_port": 0},
        {"smtp_port": 70000},
        {"public_url": "notes.example.org"},
        {"public_url": "ftp://notes.example.org"},
        {"public_url": "https://"},
        {"public_url": "https://notes.example.org/?a=1"},
    ],
)
def test_out_of_bounds_settings_are_refused(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _settings(**values)


def test_settings_within_bounds() -> None:
    settings = _settings(
        automation_max_seconds=540, smtp_port=465, public_url=" https://notes.example.org/ "
    )
    assert settings.automation_max_seconds < LEASE.total_seconds()
    assert settings.public_url == "https://notes.example.org/"
    assert _settings(public_url="").public_url is None


@pytest.mark.db
@pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")
async def test_autogenerate_drops_nothing_made_by_migrations(migrated: str) -> None:
    def removals(conn: Connection) -> list[Any]:
        context = MigrationContext.configure(conn, opts={"include_object": include_object})
        diffs = compare_metadata(context, Base.metadata)
        flat = [d for diff in diffs for d in (diff if isinstance(diff, list) else [diff])]
        return [d for d in flat if isinstance(d, tuple) and str(d[0]).startswith("remove_")]

    engine = create_async_engine(migrated)
    try:
        async with engine.connect() as conn:
            assert await conn.run_sync(removals) == []
            # Without the filter, they would go.
            unfiltered = await conn.run_sync(
                lambda c: compare_metadata(MigrationContext.configure(c), Base.metadata)
            )
        names = {
            str(d[1].name) for d in unfiltered if isinstance(d, tuple) and d[0] == "remove_table"
        }
        assert {"page_links", "page_search"} <= names
    finally:
        await engine.dispose()


@pytest.mark.db
async def test_an_underscore_matches_only_itself(
    app: FastAPI, admin: Account, migrated: str
) -> None:
    workspace = UUID(admin.workspace_id)
    engine = create_async_engine(migrated)
    try:
        async with engine.begin() as conn:
            for position, title in (("a0", "plan_v2 zorblax"), ("a1", "planxv2 zorblax")):
                await conn.execute(
                    text(
                        "INSERT INTO pages (id, workspace_id, position, title) "
                        "VALUES (gen_random_uuid(), :w, :p, :t)"
                    ),
                    {"w": workspace, "p": position, "t": title},
                )
    finally:
        await engine.dispose()
    service: SearchService = app.state.services.search
    hits = await service.search("plan_v2", [workspace])
    assert [hit.title for hit in hits] == ["plan_v2 zorblax"]


@pytest.mark.db
async def test_channel_tests_are_limited(
    client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(notifications, "test_limiter", notifications.RateLimiter(2, 60))
    channels = (await client.get("/api/v1/notifications/settings", headers=alice.headers)).json()
    bell = next(c for c in channels["channels"] if c["kind"] == "bell")
    url = f"/api/v1/notifications/channels/{bell['id']}/test"
    for _ in range(2):
        sent = await client.post(url, headers=alice.headers, json={})
        assert sent.status_code == 200
    refused = await client.post(url, headers=alice.headers, json={})
    assert refused.status_code == 429
    assert refused.json()["code"] == "too_many_attempts_wait"
    assert "Retry-After" in refused.headers


@pytest.mark.db
async def test_the_values_the_models_allow_are_those_of_the_migrations(migrated: str) -> None:
    """#979: `compare_metadata` does not look at the check constraints."""

    def values(sql: object) -> list[str]:
        return sorted(re.findall(r"'([^']*)'", str(sql)))

    def allowed(conn: Connection, table: str) -> dict[str, list[str]]:
        return {
            str(c["name"]): values(c["sqltext"]) for c in inspect(conn).get_check_constraints(table)
        }

    engine = create_async_engine(migrated)
    try:
        async with engine.connect() as conn:
            for table in Base.metadata.sorted_tables:
                found = await conn.run_sync(allowed, table.name)
                for check in table.constraints:
                    if isinstance(check, CheckConstraint):
                        assert found.get(str(check.name)) == values(check.sqltext), check.name
    finally:
        await engine.dispose()
