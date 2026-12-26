"""Cover images given by address, relayed by the server (#129)."""

import asyncio
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest

from tests.conftest import Account
from tests.test_import import PNG
from trameo.api.v1 import covers

pytestmark = pytest.mark.db

URL = "/api/v1/covers/external"


@pytest.fixture
def remote() -> Iterator[list[str]]:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        path = request.url.path
        if path == "/cover.png":
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        if path == "/moved":
            return httpx.Response(302, headers={"location": "/cover.png"})
        if path == "/plain":
            return httpx.Response(302, headers={"location": "http://images.example/cover.png"})
        if path == "/page.html":
            return httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})
        if path == "/drawing.svg":
            return httpx.Response(200, content=b"<svg/>", headers={"content-type": "image/svg+xml"})
        if path == "/huge.png":
            body = b"\0" * (covers.MAX_COVER_IMAGE + 1)
            return httpx.Response(200, content=body, headers={"content-type": "image/png"})
        return httpx.Response(404)

    covers.transport = httpx.MockTransport(handler)
    yield seen
    covers.transport = None


async def test_an_external_cover_is_relayed(
    client: httpx.AsyncClient, alice: Account, remote: list[str]
) -> None:
    got = await client.get(
        URL, headers=alice.headers, params={"url": "https://images.example/moved"}
    )
    assert got.status_code == 200
    assert got.content == PNG
    assert got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert "private" in got.headers["cache-control"]
    assert remote == ["https://images.example/moved", "https://images.example/cover.png"]


@pytest.mark.parametrize("path", ["/page.html", "/drawing.svg", "/huge.png", "/plain", "/gone"])
async def test_only_images_are_relayed(
    client: httpx.AsyncClient, alice: Account, remote: list[str], path: str
) -> None:
    got = await client.get(
        URL, headers=alice.headers, params={"url": f"https://images.example{path}"}
    )
    assert got.status_code == 502
    assert got.json()["code"] == "cover_unavailable"


async def test_relay_requires_an_account_and_an_https_address(
    client: httpx.AsyncClient, alice: Account, remote: list[str]
) -> None:
    params = {"url": "https://images.example/cover.png"}
    assert (await client.get(URL, params=params)).status_code == 401
    plain = await client.get(
        URL, headers=alice.headers, params={"url": "http://images.example/cover.png"}
    )
    assert plain.status_code == 422
    assert remote == []


async def test_relay_never_reaches_the_server_network(
    client: httpx.AsyncClient, alice: Account
) -> None:
    # The real guarded client: refused before any connection.
    for address in ("https://127.0.0.1/x.png", "https://169.254.169.254/latest"):
        got = await client.get(URL, headers=alice.headers, params={"url": address})
        assert got.status_code == 502


async def test_relays_per_account_are_limited(
    client: httpx.AsyncClient, alice: Account, remote: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An account cannot use the relay without bound (#291)."""
    monkeypatch.setattr(covers, "account_limiter", covers.RateLimiter(limit=2, window=60))
    params = {"url": "https://images.example/cover.png"}
    for _ in range(2):
        assert (await client.get(URL, headers=alice.headers, params=params)).status_code == 200
    refused = await client.get(URL, headers=alice.headers, params=params)
    assert refused.status_code == 429
    assert refused.json()["code"] == "too_many_requests"
    assert int(refused.headers["retry-after"]) >= 1
    assert len(remote) == 2


class _Drip(httpx.AsyncBaseTransport):
    """A host that sends an image without ever ending it."""

    open = 0
    most = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            self.open += 1
            self.most = max(self.most, self.open)
            try:
                while True:
                    yield b"\0"
                    await asyncio.sleep(0.01)
            finally:
                self.open -= 1

        stream = body()

        class Stream(httpx.AsyncByteStream):
            def __aiter__(self) -> AsyncIterator[bytes]:
                return stream

            async def aclose(self) -> None:
                await stream.aclose()  # type: ignore[attr-defined]

        return httpx.Response(200, headers={"content-type": "image/png"}, stream=Stream())


async def test_a_host_cannot_hold_images_without_end(
    client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    drip = _Drip()
    monkeypatch.setattr(covers, "transport", drip)
    monkeypatch.setattr(covers, "MAX_SECONDS", 0.5)
    got = await asyncio.gather(
        *(
            client.get(URL, headers=alice.headers, params={"url": f"https://a.example/{i}.png"})
            for i in range(20)
        )
    )
    assert {g.status_code for g in got} == {502}
    assert 0 < drip.most <= covers.MAX_PER_ACCOUNT
    assert drip.open == 0
