"""Web Push (#222): encryption, VAPID, the channel and the removal of expired devices."""

import json
from uuid import UUID

import http_ece  # type: ignore[import-untyped]
import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi import FastAPI

from tests.conftest import Account
from trameo.core.crypto import KeyBox, generate_master_key, parse_master_key
from trameo.core.network import AddressPolicy
from trameo.core.webpush import (
    PushError,
    Subscription,
    Vapid,
    b64url,
    encrypt,
    send,
    unb64url,
)
from trameo.jobs.notifications import NotificationDirectory
from trameo.notifications import NotificationService, core_registry
from trameo.notifications.registry import WEBPUSH, Message, Recipient
from trameo.notifications.webpush_channel import endpoint_hash, push_message, webpush_kind

OPEN = AddressPolicy(open=True)
ENDPOINT = "https://push.example.org/send/abc123"
RECIPIENT = Recipient(UUID(int=3), "a@exemple.fr", "Ana", "fr", "UTC")


class Browser:
    """The receiving side: its keys, and what decrypts a push."""

    def __init__(self) -> None:
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.public = self.private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        self.auth = b"0123456789abcdef"

    def subscription(self, endpoint: str = ENDPOINT) -> dict[str, str]:
        return {"endpoint": endpoint, "p256dh": b64url(self.public), "auth": b64url(self.auth)}

    def decrypt(self, body: bytes) -> dict[str, object]:
        plain = http_ece.decrypt(
            body, private_key=self.private, auth_secret=self.auth, version="aes128gcm"
        )
        return json.loads(plain)


class PushService:
    def __init__(self, status: int = 201) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(self.status)

        return httpx.MockTransport(handle)


def vapid() -> Vapid:
    return Vapid.from_master_key(parse_master_key(generate_master_key()), "https://n.org")


def test_encryption_is_readable_by_the_browser() -> None:
    browser = Browser()
    sub = Subscription.parse(**browser.subscription())
    body = encrypt(sub, b'{"title": "Bonjour \\u00e9"}')
    assert browser.decrypt(body) == {"title": "Bonjour é"}


def test_subscriptions_are_checked() -> None:
    browser = Browser()
    good = browser.subscription()
    for bad in (
        {**good, "endpoint": "http://push.example.org/x"},
        {**good, "p256dh": b64url(b"short")},
        {**good, "auth": b64url(b"x" * 8)},
        {**good, "p256dh": b64url(b"\x04" + b"\x00" * 64)},
    ):
        with pytest.raises(ValueError, match="invalid_subscription"):
            Subscription.parse(**bad)


def test_vapid_signature_and_stable_key() -> None:
    master = parse_master_key(generate_master_key())
    first = Vapid.from_master_key(master, "https://n.org")
    assert first.public_key == Vapid.from_master_key(master, "https://n.org").public_key
    header = first.authorization(ENDPOINT, now=1_800_000_000)
    token, key = header.removeprefix("vapid t=").split(", k=")
    assert unb64url(key) == first.public_key
    head, claims, signature = token.split(".")
    assert json.loads(unb64url(claims)) == {
        "aud": "https://push.example.org",
        "exp": 1_800_000_000 + 12 * 3600,
        "sub": "https://n.org",
    }
    raw = unb64url(signature)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), first.public_key)
    der = encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:]))
    public.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


async def test_send_headers_and_errors() -> None:
    browser = Browser()
    service = PushService()
    sub = Subscription.parse(**browser.subscription())
    keys = vapid()
    await send(
        keys, sub, {"title": "x"}, policy=OPEN, urgency="high", transport=service.transport()
    )
    request = service.requests[0]
    assert request.headers["content-encoding"] == "aes128gcm"
    assert request.headers["urgency"] == "high"
    assert request.headers["ttl"] == "86400"
    assert request.headers["authorization"].startswith("vapid t=")
    assert browser.decrypt(request.content) == {"title": "x"}
    with pytest.raises(PushError, match="HTTP 500"):
        await send(keys, sub, {}, policy=OPEN, transport=PushService(500).transport())
    local = Subscription.parse(**browser.subscription("https://127.0.0.1/x"))
    with pytest.raises(PushError, match="address not allowed"):
        await send(keys, local, {}, policy=AddressPolicy.restricted(()))


def test_push_message() -> None:
    m = Message(
        "Ana vous a mentionné", "Le plan", "urgent", "https://n.org/p/1", page_id=UUID(int=5)
    )
    assert push_message([m], "fr") == {
        "title": "Ana vous a mentionné",
        "body": "Le plan",
        "link": "https://n.org/p/1",
        "severity": "urgent",
        "tag": f"page:{UUID(int=5)}",
    }
    digest = push_message([m, m], "fr")
    assert digest["title"] == "2 notifications"
    assert digest["severity"] == "urgent"


async def test_devices_and_expired_subscriptions(app: FastAPI, alice: Account) -> None:
    browser = Browser()
    service = PushService()
    services = app.state.services
    box = KeyBox.from_settings(generate_master_key())
    keys = vapid()
    registry = core_registry(None, box, OPEN, keys)
    registry.kinds[WEBPUSH] = webpush_kind(keys, box, OPEN, service.transport())
    directory = NotificationDirectory(
        services.settings, services.identity, services.access, services.documents
    )
    notifications = NotificationService(services.engine, registry, directory, "https://n.org")
    user = UUID(alice.user_id)

    channel = await notifications.add_channel(
        user, WEBPUSH, "Firefox on Linux", browser.subscription()
    )
    assert channel.settings == {
        "summary": "push.example.org",
        "endpoint_hash": endpoint_hash(ENDPOINT),
    }
    assert await notifications.test(user, channel.id, "high") is None
    shown = browser.decrypt(service.requests[-1].content)
    assert shown["severity"] == "high"
    assert shown["link"] == "https://n.org"

    # The push service says the subscription is gone: the device is removed.
    service.status = 410
    assert await notifications.test(user, channel.id, "normal") == "gone"
    info = await notifications.settings(user)
    assert all(c.id != channel.id for c in info.channels)


async def test_push_key_without_master_key(client: httpx.AsyncClient, alice: Account) -> None:
    response = await client.get("/api/v1/notifications/push-key", headers=alice.headers)
    assert response.status_code == 200
    assert response.json() == {"public_key": None}
