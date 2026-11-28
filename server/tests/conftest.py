"""Fixtures : un vrai PostgreSQL 19 dans un conteneur, migré, pour toute la session de tests."""

import os
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from fastapi import FastAPI
from testcontainers.community.postgres import PostgresContainer

from trameo.core.config import Settings, get_settings

POSTGRES_IMAGE = "postgres:19"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    with PostgresContainer(POSTGRES_IMAGE, driver="asyncpg") as pg:
        url = pg.get_connection_url()
        os.environ["TRAMEO_DATABASE_URL"] = url
        os.environ["TRAMEO_ENV"] = "test"
        get_settings.cache_clear()
        yield url


@pytest.fixture(scope="session")
def migrated(database_url: str) -> str:
    from trameo.cli import _migrate

    _migrate()
    return database_url


@pytest.fixture(scope="session")
async def app(migrated: str) -> AsyncIterator[FastAPI]:
    from trameo.api.app import create_app

    application = create_app(Settings(database_url=migrated, env="test"))
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
