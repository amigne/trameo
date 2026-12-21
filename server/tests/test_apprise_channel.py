"""Channel to ntfy and other services through Apprise (#221)."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account
from trameo.core.crypto import KeyBox, generate_master_key
from trameo.core.network import AddressPolicy
from trameo.jobs.notifications import NotificationDirectory
from trameo.notifications import NotificationService, core_registry
from trameo.notifications.apprise_channel import (
    ChannelSettingsError,
    apprise_kind,
    check,
    compose,
    summary,
    with_priority,
)
from trameo.notifications.registry import Message, Recipient
from trameo.notifications.service import Refused

LOCAL = AddressPolicy.restricted(["127.0.0.0/8"])
RECIPIENT = Recipient(UUID(int=1), "a@exemple.fr", "Ana", "en", "UTC")
CHANNEL = UUID(int=42)


class Receiver:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, str], bytes]] = []


@pytest.fixture
def receiver() -> Iterator[tuple[Receiver, int]]:
    """A local HTTP server that records what it receives (ntfy, Gotify)."""
    seen = Receiver()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            seen.requests.append((self.path, dict(self.headers.items()), self.rfile.read(length)))
            body = b'{"id": "1"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield seen, server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def test_summary_never_shows_a_secret() -> None:
    assert summary("ntfys://tk_secret@ntfy.example.org/topic") == "ntfys://…"
    assert summary("ntfys://ntfy.sh/my-secret-topic") == "ntfys://ntfy.sh"
    # Telegram carries its bot token where the host would be.
    assert summary("tgram://123456:ABCdef/42") == "tgram://…"


def test_only_http_services_are_accepted() -> None:
    assert check(" ntfys://ntfy.sh/topic ") == "ntfys://ntfy.sh/topic"
    for url in ("mailto://user:pass@example.org", "xmpp://a@b.org", "file:///etc/passwd"):
        with pytest.raises(ChannelSettingsError, match="unsupported_service"):
            check(url)
    with pytest.raises(ChannelSettingsError, match="invalid_url"):
        check("")


def test_one_url_names_one_service() -> None:
    """#364: Apprise reads several services from one text; only one is accepted."""
    for url in (
        "ntfys://ntfy.sh/topic json://127.0.0.1/x",
        "ntfys://ntfy.sh/topic,json://127.0.0.1/x",
        "ntfys://ntfy.sh/topic, mailto://user:pass@example.org",
        "ntfys://ntfy.sh/a ntfys://ntfy.sh/b",
    ):
        with pytest.raises(ChannelSettingsError, match="invalid_url"):
            check(url)
    # A comma inside one service's settings stays one service.
    assert check("ntfys://ntfy.sh/topic?tags=a,b") == "ntfys://ntfy.sh/topic?tags=a,b"


def test_a_sealed_url_naming_several_services_is_not_sent() -> None:
    """#364: a URL saved before the check is refused when sending."""
    from trameo.core.network import AddressPolicy
    from trameo.notifications.apprise_channel import _send
    from trameo.notifications.registry import DeliveryError

    with pytest.raises(DeliveryError, match="invalid_url"):
        _send(
            "ntfys://ntfy.sh/topic json://127.0.0.1/x",
            "Title",
            "Body",
            False,
            AddressPolicy.restricted([]),
        )


def test_priority_follows_the_severity_unless_set() -> None:
    assert with_priority("ntfy://h.org/t", "urgent") == "ntfy://h.org/t?priority=max"
    assert with_priority("ntfy://h.org/t?priority=min", "urgent") == "ntfy://h.org/t?priority=min"
    assert with_priority("gotifys://h.org/tok", "low") == "gotifys://h.org/tok?priority=low"
    assert with_priority("discord://a/b", "urgent") == "discord://a/b"


def test_title_only_sends_no_page_text() -> None:
    message = Message("Ana mentioned you", "The secret plan", "normal", "https://n.org/p/1")
    title, body = compose([message], "en", title_only=True)
    assert title == "Ana mentioned you"
    assert "secret" not in body
    assert "https://n.org/p/1" in body
    title, body = compose([message, message], "fr", title_only=True)
    assert title == "2 notifications"
    assert "secret" not in body
    _, body = compose([message], "en", title_only=False)
    assert "The secret plan" in body


async def test_ntfy_and_gotify_through_the_guard(receiver: tuple[Receiver, int]) -> None:
    seen, port = receiver
    box = KeyBox.from_settings(generate_master_key())
    message = Message("Ana mentioned you", "The plan", "urgent", "https://n.org/p/1")
    kind = apprise_kind(box, LOCAL)
    assert kind.configure is not None
    assert kind.send is not None
    assert kind.describe is not None

    ntfy = kind.configure(
        {"url": f"ntfy://127.0.0.1:{port}/trameo", "title_only": True}, {}, CHANNEL
    )
    assert f"{port}" not in json.dumps(ntfy)  # sealed
    assert kind.describe(ntfy) == {"summary": "ntfy://127.0.0.1", "title_only": True}
    await kind.send(RECIPIENT, ntfy, [message], False, CHANNEL)
    path, headers, body = seen.requests[-1]
    sent = json.loads(body) if body.startswith(b"{") else {"message": body.decode()}
    assert path.startswith("/trameo") or sent.get("topic") == "trameo"
    text = json.dumps(sent) + json.dumps(headers)
    assert "Ana mentioned you" in text
    assert "The plan" not in text
    assert "max" in text or '"priority": 5' in text

    gotify = kind.configure({"url": f"gotify://127.0.0.1:{port}/Atoken123"}, {}, CHANNEL)
    await kind.send(RECIPIENT, gotify, [message], False, CHANNEL)
    path, _, body = seen.requests[-1]
    assert path.startswith("/message")
    sent = json.loads(body)
    assert sent["title"] == "Ana mentioned you"
    assert "The plan" in sent["message"]

    # Without the local network allowed, the address guard stops the request.
    blocked = apprise_kind(box, AddressPolicy.restricted(()))
    assert blocked.send is not None
    count = len(seen.requests)
    with pytest.raises(Exception, match="address not allowed"):
        await blocked.send(RECIPIENT, ntfy, [message], False, CHANNEL)
    assert len(seen.requests) == count


def test_without_master_key_the_kind_is_unavailable() -> None:
    kind = apprise_kind(None, LOCAL)
    assert kind.send is None
    assert kind.configure is not None
    with pytest.raises(ChannelSettingsError, match="no_master_key"):
        kind.configure({"url": "ntfys://ntfy.sh/t"}, {}, CHANNEL)


async def test_add_change_test_and_remove_a_channel(
    app: FastAPI, alice: Account, receiver: tuple[Receiver, int]
) -> None:
    seen, port = receiver
    services = app.state.services
    registry = core_registry(None, KeyBox.from_settings(generate_master_key()), LOCAL)
    directory = NotificationDirectory(
        services.settings, services.identity, services.access, services.documents
    )
    service = NotificationService(services.engine, registry, directory, "https://n.org")
    user = UUID(alice.user_id)

    with pytest.raises(Refused, match="unsupported_service"):
        await service.add_channel(user, "apprise", "Mail", {"url": "mailto://a@b.org"})
    with pytest.raises(Refused):
        await service.add_channel(user, "email", "Second mail", {})

    channel = await service.add_channel(
        user, "apprise", "Phone", {"url": f"ntfy://127.0.0.1:{port}/phone"}
    )
    assert channel.settings == {"summary": "ntfy://127.0.0.1", "title_only": False}
    assert channel.available

    # The URL is kept when only the option changes.
    channel = await service.update_channel(
        user, channel.id, name="My phone", settings={"title_only": True}
    )
    assert channel.name == "My phone"
    assert channel.settings["title_only"] is True
    assert await service.test(user, channel.id, "high") is None
    path, _, body = seen.requests[-1]
    assert path.startswith("/phone") or b'"phone"' in body

    info = await service.settings(user)
    assert any(c.id == channel.id for c in info.channels)
    # New channels accept high and urgent notifications by default.
    mine = [value for key, value in info.preferences.items() if key[1] == channel.id]
    assert mine
    assert all(mask == 0b1100 for mask, default in mine if default)

    builtin = next(c for c in info.channels if c.builtin)
    with pytest.raises(Refused):
        await service.delete_channel(user, builtin.id)
    await service.delete_channel(user, channel.id)
    info = await service.settings(user)
    assert all(c.id != channel.id for c in info.channels)


async def test_api_refuses_without_master_key(client: httpx.AsyncClient, alice: Account) -> None:
    response = await client.post(
        "/api/v1/notifications/channels",
        headers=alice.headers,
        json={"kind": "apprise", "name": "Phone", "settings": {"url": "ntfys://ntfy.sh/t"}},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "notification_channel_no_master_key"
