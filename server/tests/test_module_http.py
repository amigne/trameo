"""The HTTP client a module's step gets (#562): the address guard of automations."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any, cast

import pytest

from trameo.automations import module_context
from trameo.automations.module_context import StepContext
from trameo.core.config import Settings
from trameo.core.network import BlockedAddress


@pytest.fixture
async def local_server() -> AsyncIterator[str]:
    """A server on the loopback, standing for the instance's own network."""

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        yield f"http://127.0.0.1:{port}/"


def _step(monkeypatch: pytest.MonkeyPatch, allowed: str) -> StepContext:
    settings = Settings(_env_file=None, automation_allowed_networks=allowed)  # type: ignore[call-arg]
    monkeypatch.setattr(module_context, "get_settings", lambda: settings)
    return StepContext(cast(Any, object()), "demo")


async def test_a_module_cannot_reach_the_server_network(
    local_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _step(monkeypatch, "").http() as client:
        with pytest.raises(BlockedAddress):
            await client.get(local_server)


async def test_a_network_the_administrator_allows_is_reached(
    local_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _step(monkeypatch, " 127.0.0.0/8 , ").http() as client:
        response = await client.get(local_server)
    assert (response.status_code, response.text) == (200, "ok")
