"""Fixtures: a real PostgreSQL 19 (with pgvector) in a container, migrated, for the whole test session."""

import os
import tempfile
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from testcontainers.community.postgres import PostgresContainer

from trameo.api.security import COOKIE
from trameo.core.config import Settings, get_settings

POSTGRES_IMAGE = "pgvector/pgvector:0.8.7-pg19-trixie"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    with PostgresContainer(POSTGRES_IMAGE, driver="asyncpg") as pg:
        url = pg.get_connection_url()
        os.environ["TRAMEO_DATABASE_URL"] = url
        os.environ["TRAMEO_ENV"] = "test"
        os.environ["TRAMEO_FILES_DIR"] = tempfile.mkdtemp(prefix="trameo-files-")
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


def _generation(database_url: str) -> str:
    """Restore generation of the test instance (ADR 0019), required by `/sync`."""
    import psycopg

    dsn = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    with psycopg.connect(dsn) as conn:
        row = conn.execute("SELECT generation FROM instance").fetchone()
    assert row is not None
    return str(row[0])


@pytest.fixture(scope="session")
def server_url(migrated: str) -> Iterator[str]:
    """A real Uvicorn server in a thread, for the WebSocket tests."""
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
            raise RuntimeError("the test server did not start")
        time.sleep(0.05)
    yield f"ws://127.0.0.1:{port}/sync?generation={_generation(migrated)}"
    server.should_exit = True
    thread.join(timeout=10)


# --- Comptes ------------------------------------------------------------------

PASSWORD = "mot de passe de test"  # noqa: S105 - test account


@dataclass
class Account:
    """A test account and its session (cookie)."""

    token: str
    user_id: str
    email: str
    workspace_id: str
    root_doc_id: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Cookie": f"{COOKIE}={self.token}"}


async def _personal(client: httpx.AsyncClient, token: str) -> dict[str, Any]:
    response = await client.get("/api/v1/workspaces", headers={"Cookie": f"{COOKIE}={token}"})
    assert response.status_code == 200, response.text
    personal = response.json()[0]
    assert personal["personal"]
    return dict(personal)


@pytest.fixture(scope="session")
async def admin(app: FastAPI) -> AsyncIterator[Account]:
    """The first account, created with the setup code.

    A workspace created "before accounts" already exists: the first account must adopt it.
    """
    from trameo.api.bootstrap import Services

    services: Services = app.state.services
    legacy = await services.workspaces.create("Mon espace")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        state = (await c.get("/api/v1/auth/session")).json()
        assert state == {"user": None, "setup_required": True}
        code = await services.identity.issue_setup_code()
        assert code is not None
        response = await c.post(
            "/api/v1/auth/setup",
            json={
                "setup_code": code.lower().replace("-", " "),
                "email": "Admin@Exemple.fr",
                "name": "Admin",
                "password": PASSWORD,
            },
        )
        assert response.status_code == 201, response.text
        token = response.cookies[COOKIE]
        personal = await _personal(c, token)
        assert personal["id"] == str(legacy.id)
        yield Account(
            token,
            response.json()["id"],
            "admin@exemple.fr",
            personal["id"],
            personal["root_doc_id"],
        )


MakeAccount = Callable[..., Awaitable[Account]]


@pytest.fixture
async def make_account(app: FastAPI, admin: Account) -> MakeAccount:
    """Creates an account through an invitation, possibly a member of a shared workspace."""
    transport = httpx.ASGITransport(app=app)

    async def make(workspace_id: str | None = None, role: str = "editor") -> Account:
        email = f"u{uuid.uuid4().hex[:10]}@exemple.fr"
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            invite = await c.post(
                "/api/v1/invitations",
                headers=admin.headers,
                json={"email": email, "workspace_id": workspace_id, "role": role},
            )
            assert invite.status_code == 201, invite.text
            accepted = await c.post(
                f"/api/v1/invitations/token/{invite.json()['token']}/accept",
                json={"name": "Testeur", "password": PASSWORD},
            )
            assert accepted.status_code == 201, accepted.text
            token = accepted.cookies[COOKIE]
            personal = await _personal(c, token)
        return Account(token, accepted.json()["id"], email, personal["id"], personal["root_doc_id"])

    return make


@pytest.fixture
async def alice(make_account: MakeAccount) -> Account:
    return await make_account()


async def attach_page(database_url: str, workspace_id: str) -> str:
    """Declares a page in a workspace's projection, without going through its Yjs tree."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    page_id = str(uuid.uuid4())
    engine = create_async_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO pages (id, workspace_id, position, title) "
                "VALUES (:id, :w, 'a0', 'test')"
            ),
            {"id": page_id, "w": workspace_id},
        )
    await engine.dispose()
    return page_id
