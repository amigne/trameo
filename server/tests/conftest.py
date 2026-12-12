"""Fixtures: a real PostgreSQL 19 (with pgvector) in a container, migrated, for the session."""

import asyncio
import faulthandler
import os
import tempfile
import threading
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Generator, Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from testcontainers.community.postgres import PostgresContainer

from trameo.api.security import COOKIE
from trameo.core.config import Settings, get_settings

# Same image and digest as docker-compose.yml (#293).
POSTGRES_IMAGE = (
    "pgvector/pgvector:0.8.7-pg19-trixie"
    "@sha256:ace863afa68a13560603dc7366fad0adb4f5ddd0a21c8f06418195f32e03fa08"
)

# --- Watchdog (#280) ------------------------------------------------------------------------
# A test stuck longer than this (seconds; 0 turns it off) stops the suite with the stacks of
# every thread and asyncio task, and the database sessions waiting for a lock, instead of
# hanging until the CI job's timeout without a trace.
TEST_TIMEOUT = float(os.environ.get("TRAMEO_TEST_TIMEOUT", "300"))

_report_fd: list[int] = []
_loop: list[asyncio.AbstractEventLoop] = []


def pytest_configure(config: pytest.Config) -> None:
    # Output capture is off at this point: keep the real standard error for the report.
    _report_fd.append(os.dup(2))


@pytest.fixture(scope="session", autouse=True)
async def _watched_loop() -> None:
    """Remembers the session's event loop, whose tasks the watchdog shows."""
    _loop.append(asyncio.get_running_loop())


def _stuck(nodeid: str) -> None:
    out = os.fdopen(_report_fd[0], "w", closefd=False)
    out.write(f"\n\n*** {nodeid} has been running for more than {TEST_TIMEOUT:g} s ***\n")
    out.write("\n--- Threads ---\n")
    out.flush()
    faulthandler.dump_traceback(out, all_threads=True)
    out.write("\n--- asyncio tasks ---\n")
    for loop in _loop[:1]:
        try:
            for task in list(asyncio.all_tasks(loop)):
                out.write(f"\n{task!r}\n")
                task.print_stack(file=out)
        except Exception as exc:  # the loop's thread may be changing them
            out.write(f"(tasks unavailable: {exc!r})\n")
    out.write("\n--- Database sessions ---\n")
    try:
        out.write(_database_sessions())
    except Exception as exc:
        out.write(f"(unavailable: {exc!r})\n")
    out.flush()
    os._exit(1)


def _database_sessions() -> str:
    import psycopg

    url = os.environ.get("TRAMEO_DATABASE_URL")
    if not url:
        return "(no database yet)\n"
    dsn = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    with psycopg.connect(dsn, connect_timeout=5, autocommit=True) as conn:
        conn.execute("SET statement_timeout = '5s'")
        rows = conn.execute(
            "SELECT pid, pg_blocking_pids(pid), state, wait_event_type, wait_event,"
            " now() - xact_start, left(query, 200) FROM pg_stat_activity"
            " WHERE datname = current_database() AND pid <> pg_backend_pid()"
            " ORDER BY pid"
        ).fetchall()
    return "".join(
        f"pid {r[0]} blocked by {r[1]} {r[2]} {r[3]}/{r[4]} in transaction for {r[5]}: {r[6]}\n"
        for r in rows
    )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(
    item: pytest.Item, nextitem: pytest.Item | None
) -> Generator[None, object, object]:
    if TEST_TIMEOUT <= 0:
        return (yield)
    timer = threading.Timer(TEST_TIMEOUT, _stuck, args=(item.nodeid,))
    timer.daemon = True
    timer.start()
    try:
        return (yield)
    finally:
        timer.cancel()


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


def _app_settings(database_url: str) -> Settings:
    """Settings of the test applications. Their connections prepare each statement anew:
    the migration tests rewind and upgrade the schema (`ALTER TABLE pages …`) under them,
    and a plan prepared before would then fail (`InvalidCachedStatementError`)."""
    separator = "&" if "?" in database_url else "?"
    url = f"{database_url}{separator}prepared_statement_cache_size=0"
    return Settings(database_url=url, env="test")


@pytest.fixture(scope="session")
async def app(migrated: str) -> AsyncIterator[FastAPI]:
    from trameo.api.app import create_app

    application = create_app(_app_settings(migrated))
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
        create_app(_app_settings(migrated)),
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
