"""What a service called by the server may send back, and for how long."""

import asyncio
import contextlib
import gzip
import threading
import time
import zlib
from collections.abc import AsyncIterator, Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from trameo.ai.providers import base
from trameo.core import network, webhooks, webpush
from trameo.core.network import AddressPolicy, guarded_sockets
from trameo.notifications.apprise_channel import ChannelSettingsError, _send, check
from trameo.notifications.registry import DeliveryError

LOCAL = AddressPolicy.restricted(["127.0.0.0/8"])
type Answer = Callable[[BaseHTTPRequestHandler], None]


@pytest.fixture
def serve() -> Iterator[Callable[[Answer], int]]:
    servers: list[ThreadingHTTPServer] = []

    def start(answer: Answer) -> int:
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                with contextlib.suppress(OSError):  # the server gave up
                    answer(self)

            def log_message(self, *args: object) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return int(server.server_address[1])

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _endless(handler: BaseHTTPRequestHandler) -> None:
    handler.send_response(200)
    handler.end_headers()
    for _ in range(200):  # 200 MiB
        handler.wfile.write(b"x" * 1024 * 1024)


def _compressed(handler: BaseHTTPRequestHandler) -> None:
    handler.send_response(200)
    handler.send_header("Content-Encoding", "gzip")
    handler.end_headers()
    handler.wfile.write(gzip.compress(b"x" * 50 * 1024 * 1024))


def _slow(handler: BaseHTTPRequestHandler) -> None:
    handler.send_response(200)
    handler.end_headers()
    for _ in range(200):
        handler.wfile.write(b"x")
        handler.wfile.flush()
        time.sleep(0.1)


def _fine(handler: BaseHTTPRequestHandler) -> None:
    handler.send_response(200)
    handler.end_headers()
    handler.wfile.write(b"{}")


@pytest.mark.parametrize("scheme", ["discord://123/abc", "slack://T1/B1/abc", "tgram://123:abc/4"])
def test_a_service_does_not_name_a_file_of_the_server(scheme: str, tmp_path: Path) -> None:
    file = tmp_path / "message.json"
    file.write_text('{"content": "local"}')
    for name in ("template", "TEMPLATE"):
        for path in (str(file), f"file://{file}", "/nowhere"):
            url = f"{scheme}?{name}={path}"
            with pytest.raises(ChannelSettingsError, match="invalid_url"):
                check(url)
            # Saved before this check.
            with pytest.raises(DeliveryError, match="invalid_url"):
                _send(url, "Title", "Body", False, LOCAL)


@pytest.mark.parametrize("answer", [_endless, _compressed])
def test_an_apprise_reply_is_limited(serve: Callable[[Answer], int], answer: Answer) -> None:
    import requests

    port = serve(answer)
    with guarded_sockets(LOCAL), pytest.raises(requests.ConnectionError, match="too large"):
        requests.post(f"http://127.0.0.1:{port}/", timeout=5)
    with pytest.raises(DeliveryError):
        _send(f"json://127.0.0.1:{port}/", "Title", "Body", False, LOCAL)


def test_an_apprise_exchange_is_limited_in_time(serve: Callable[[Answer], int]) -> None:
    import requests

    port = serve(_slow)
    began = time.monotonic()
    with (
        guarded_sockets(LOCAL, seconds=1),
        pytest.raises(requests.ConnectionError, match="too long"),
    ):
        requests.post(f"http://127.0.0.1:{port}/", timeout=1000)
    assert time.monotonic() - began < 5


def test_an_ordinary_apprise_reply_is_read(serve: Callable[[Answer], int]) -> None:
    import requests

    port = serve(_fine)
    with guarded_sockets(LOCAL):
        assert requests.post(f"http://127.0.0.1:{port}/", timeout=5).json() == {}
    _send(f"json://127.0.0.1:{port}/", "Title", "Body", False, LOCAL)
    # Outside the block, nothing is watched.
    assert network._sync_guard.get() is None


async def test_a_webhook_reply_is_limited(serve: Callable[[Answer], int]) -> None:
    reply = await webhooks.send_json(
        "POST", f"http://127.0.0.1:{serve(_endless)}/", {}, policy=LOCAL
    )
    assert reply.body == "x" * webhooks.MAX_REPLY
    reply = await webhooks.send_json(
        "POST", f"http://127.0.0.1:{serve(_compressed)}/", {}, policy=LOCAL
    )
    assert reply.body == "x" * webhooks.MAX_REPLY


async def test_a_webhook_is_limited_in_time(
    serve: Callable[[Answer], int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(webhooks, "MAX_SECONDS", 0.5)
    with pytest.raises(webhooks.WebhookError, match="too long") as failure:
        await webhooks.send_json("POST", f"http://127.0.0.1:{serve(_slow)}/", {}, policy=LOCAL)
    assert failure.value.temporary


class _Body(httpx.AsyncByteStream):
    def __init__(self, size: int) -> None:
        self.size = size
        self.read = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while self.read < self.size:
            self.read += 1024 * 1024
            yield b"data: x\n" * (128 * 1024)
            await asyncio.sleep(0)


async def test_the_body_of_a_push_service_is_not_read() -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    point = key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    subscription = webpush.Subscription("https://push.example.org/x", point, b"0" * 16)
    body = _Body(100 * 1024 * 1024)
    await webpush.send(
        webpush.Vapid.from_master_key(b"1" * 32, "mailto:a@example.org"),
        subscription,
        {},
        policy=AddressPolicy(open=True),
        transport=httpx.MockTransport(lambda _: httpx.Response(201, stream=body)),
    )
    assert body.read == 0


async def test_a_streamed_answer_is_limited() -> None:
    body = _Body(100 * 1024 * 1024)
    with pytest.raises(base.ProviderError, match="too_large"):
        async for _ in base.read_lines(httpx.Response(200, stream=body)):
            pass
    assert body.read <= base.MAX_ANSWER + 2 * 1024 * 1024


async def test_a_compressed_webhook_reply_is_read_up_to_the_limit() -> None:
    def reply(content: bytes, encoding: str = "gzip") -> httpx.MockTransport:
        headers = {"Content-Encoding": encoding, "Content-Type": "application/json"}
        return httpx.MockTransport(
            lambda _: httpx.Response(200, headers=headers, stream=httpx.ByteStream(content))
        )

    async def body(transport: httpx.MockTransport) -> Any:
        url = "https://example.org/hook"
        return (await webhooks.send_json("POST", url, {}, policy=LOCAL, transport=transport)).body

    assert await body(reply(gzip.compress(b'{"id": 42}'))) == {"id": 42}
    assert await body(reply(zlib.compress(b'{"id": 42}'), "deflate")) == {"id": 42}
    assert len(await body(reply(gzip.compress(b"x" * 10_000_000)))) == webhooks.MAX_REPLY
    assert await body(reply(b"not compressed")) == ""
