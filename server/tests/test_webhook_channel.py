"""Generic webhook notification channel (#223) and the shared webhook sender."""

import json
import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account
from trameo.core.crypto import KeyBox, generate_master_key
from trameo.core.network import AddressPolicy
from trameo.core.webhooks import (
    SIGNATURE_HEADER,
    WebhookError,
    check_headers,
    post_json,
    sign,
    verify,
)
from trameo.jobs.notifications import NotificationDirectory
from trameo.notifications import NotificationService, core_registry
from trameo.notifications.registry import WEBHOOK, Message, Recipient
from trameo.notifications.service import Refused
from trameo.notifications.webhook_channel import webhook_kind

RECIPIENT = Recipient(UUID(int=7), "a@exemple.fr", "Ana", "en", "UTC")
CHANNEL = UUID(int=42)
OPEN = AddressPolicy(open=True)


class Receiver:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(self.status)

        return httpx.MockTransport(handle)


def test_signature_round_trip() -> None:
    body = b'{"a":1}'
    header = sign("s3cret", body, 1_700_000_000)
    assert header.startswith("t=1700000000,v1=")
    assert verify("s3cret", body, header, now=1_700_000_100)
    assert not verify("other", body, header, now=1_700_000_100)
    assert not verify("s3cret", b'{"a":2}', header, now=1_700_000_100)
    # Too old: a replay.
    assert not verify("s3cret", body, header, now=1_700_001_000)


def test_headers_are_checked() -> None:
    assert check_headers({"Authorization": "Bearer x"}) == {"Authorization": "Bearer x"}
    for bad in ({"Host": "x"}, {"X-Trameo-Signature": "x"}, {"A": "b\r\nC: d"}, {"a b": "c"}):
        with pytest.raises(ValueError, match="invalid_headers"):
            check_headers(bad)


async def test_post_json_signs_and_reports_errors() -> None:
    receiver = Receiver()
    status = await post_json(
        "https://hooks.example.org/in",
        {"x": "é"},
        policy=OPEN,
        headers={"Authorization": "Bearer k"},
        secret="s3cret",  # noqa: S106 - a test secret
        transport=receiver.transport(),
    )
    assert status == 200
    request = receiver.requests[0]
    assert request.headers["authorization"] == "Bearer k"
    assert request.headers["content-type"] == "application/json"
    assert verify(
        "s3cret", request.content, request.headers[SIGNATURE_HEADER], now=int(time.time())
    )
    assert json.loads(request.content) == {"x": "é"}

    with pytest.raises(WebhookError, match="HTTP 500"):
        await post_json(
            "https://hooks.example.org/in", {}, policy=OPEN, transport=Receiver(500).transport()
        )


async def test_the_guard_stops_private_addresses() -> None:
    with pytest.raises(WebhookError, match="address not allowed"):
        await post_json("http://127.0.0.1:9/in", {}, policy=AddressPolicy.restricted(()))


async def test_payload_and_title_only() -> None:
    receiver = Receiver()
    box = KeyBox.from_settings(generate_master_key())
    kind = webhook_kind(box, OPEN, receiver.transport())
    assert kind.configure is not None
    assert kind.send is not None
    assert kind.describe is not None
    config = kind.configure(
        {
            "url": "https://hooks.example.org/in?key=s3cret.value",
            "headers": {"Authorization": "Bearer k"},
            "secret": "s3cret",
            "title_only": True,
        },
        {},
        CHANNEL,
    )
    stored = json.dumps(config)
    # A dot: never in the base64 of the sealed value.
    assert "s3cret.value" not in stored
    assert "Bearer" not in stored
    assert "s3cret" not in stored
    assert kind.describe(config) == {
        "summary": "https://hooks.example.org",
        "title_only": True,
        "header_names": ["Authorization"],
        "signed": True,
    }
    page, workspace = uuid4(), uuid4()
    created = datetime(2026, 12, 11, 8, 0, tzinfo=UTC)
    message = Message(
        "Ana mentioned you",
        "The secret plan",
        "normal",
        "https://n.org/p/1",
        event_type="comments.mention",
        page_id=page,
        workspace_id=workspace,
        created_at=created,
    )
    await kind.send(RECIPIENT, config, [message], False, CHANNEL)
    request = receiver.requests[-1]
    assert str(request.url) == "https://hooks.example.org/in?key=s3cret.value"
    assert verify(
        "s3cret", request.content, request.headers[SIGNATURE_HEADER], now=int(time.time())
    )
    sent = json.loads(request.content)
    assert sent["version"] == 1
    assert sent["kind"] == "notification"
    assert sent["recipient"] == {"id": str(RECIPIENT.user_id)}
    assert sent["notifications"] == [
        {
            "event_type": "comments.mention",
            "title": "Ana mentioned you",
            "body": "",
            "severity": "normal",
            "link": "https://n.org/p/1",
            "page_id": str(page),
            "workspace_id": str(workspace),
            "created_at": created.isoformat(),
        }
    ]

    # The secret removed, the option off, a digest: unsigned, with the body.
    config = kind.configure({"secret": "", "title_only": False}, config, CHANNEL)
    assert kind.describe(config)["signed"] is False
    await kind.send(RECIPIENT, config, [message, message], True, CHANNEL)
    request = receiver.requests[-1]
    assert SIGNATURE_HEADER not in request.headers
    sent = json.loads(request.content)
    assert sent["kind"] == "digest"
    assert sent["notifications"][1]["body"] == "The secret plan"


async def test_add_test_and_remove(app: FastAPI, alice: Account) -> None:
    receiver = Receiver()
    services = app.state.services
    box = KeyBox.from_settings(generate_master_key())
    registry = core_registry(None, box, OPEN)
    registry.kinds[WEBHOOK] = webhook_kind(box, OPEN, receiver.transport())
    directory = NotificationDirectory(
        services.settings, services.identity, services.access, services.documents
    )
    service = NotificationService(services.engine, registry, directory, "https://n.org")
    user = UUID(alice.user_id)

    with pytest.raises(Refused, match="invalid_url"):
        await service.add_channel(user, WEBHOOK, "Hook", {"url": "ftp://x.org"})
    channel = await service.add_channel(
        user, WEBHOOK, "Hook", {"url": "https://hooks.example.org/in", "secret": "s"}
    )
    assert channel.settings["signed"] is True
    assert await service.test(user, channel.id, "high") is None
    sent = json.loads(receiver.requests[-1].content)
    assert sent["notifications"][0]["severity"] == "high"
    assert sent["notifications"][0]["event_type"] == "notifications.test"

    receiver.status = 404
    assert await service.test(user, channel.id, "normal") == "HTTP 404"
    await service.delete_channel(user, channel.id)
