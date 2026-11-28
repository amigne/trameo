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


@pytest.fixture(scope="session")
def server_url(migrated: str) -> Iterator[str]:
    """Un vrai serveur Uvicorn dans un fil d'exécution, pour les tests WebSocket."""
    import socket
    import threading
    import time

    import uvicorn

    from trameo.api.app import create_app

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = uvicorn.Config(
        create_app(Settings(database_url=migrated, env="test")),
        host="127.0.0.1",
        port=port,
        log_level="warning",
        ws="websockets-sansio",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("le serveur de test n'a pas démarré")
        time.sleep(0.05)
    yield f"ws://127.0.0.1:{port}/sync"
    server.should_exit = True
    thread.join(timeout=10)
