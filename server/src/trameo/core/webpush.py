"""Web Push (#222): messages encrypted for one browser (RFC 8291, `aes128gcm` of RFC 8188)
and sent to its push service with a VAPID signature (RFC 8292), through the address guard.

The VAPID key pair is derived from the instance master key: nothing to store, and the
same on every process. Changing the master key changes it: push services then refuse the
old subscriptions, and each device must be turned on again.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import struct
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from trameo.core.config import Settings
from trameo.core.crypto import parse_master_key
from trameo.core.network import AddressPolicy, BlockedAddress, client_for

RECORD_SIZE = 4096
TTL_SECONDS = 24 * 3600
TIMEOUT = httpx.Timeout(15.0)
MAX_SECONDS = 30.0  # the whole exchange
# Statuses after which a subscription will never work again.
GONE = frozenset({404, 410})
_CURVE_ORDER = int("FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551", 16)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class PushError(Exception):
    """The push service did not take the message."""


class SubscriptionGone(PushError):
    """The subscription expired or was revoked: remove it."""


@dataclass(frozen=True, slots=True)
class Subscription:
    endpoint: str
    p256dh: bytes
    auth: bytes

    @classmethod
    def parse(cls, endpoint: str, p256dh: str, auth: str) -> Subscription:
        """Raises `ValueError` for an endpoint that is not https or keys of the wrong size."""
        parts = urlsplit(endpoint.strip())
        if parts.scheme != "https" or not parts.hostname or len(endpoint) > 2000:
            raise ValueError("invalid_subscription")
        try:
            key, secret = unb64url(p256dh), unb64url(auth)
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
        except ValueError as exc:
            raise ValueError("invalid_subscription") from exc
        if len(key) != 65 or len(secret) != 16:
            raise ValueError("invalid_subscription")
        return cls(endpoint.strip(), key, secret)


class Vapid:
    def __init__(self, private: ec.EllipticCurvePrivateKey, subject: str) -> None:
        self._private = private
        self.subject = subject
        self.public_key = self._private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )

    @classmethod
    def from_master_key(cls, master: bytes, subject: str) -> Vapid:
        seed = hmac.new(master, b"trameo web push vapid key", hashlib.sha256).digest()
        scalar = int.from_bytes(seed, "big") % (_CURVE_ORDER - 1) + 1
        return cls(ec.derive_private_key(scalar, ec.SECP256R1()), subject)

    def authorization(self, endpoint: str, now: int | None = None) -> str:
        parts = urlsplit(endpoint)
        claims = {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": (now or int(time.time())) + 12 * 3600,
            "sub": self.subject,
        }
        header = b64url(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
        body = b64url(json.dumps(claims, separators=(",", ":")).encode())
        signing_input = f"{header}.{body}".encode("ascii")
        r, s = decode_dss_signature(self._private.sign(signing_input, ec.ECDSA(hashes.SHA256())))
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return f"vapid t={header}.{body}.{b64url(signature)}, k={b64url(self.public_key)}"


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def encrypt(
    subscription: Subscription,
    payload: bytes,
    *,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """The body of one push: a single `aes128gcm` record (RFC 8291, section 3.4)."""
    if len(payload) > RECORD_SIZE - 17 - 86:
        raise PushError("message too long")
    salt = salt or os.urandom(16)
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    sender_public = sender.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    receiver = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), subscription.p256dh)
    shared = sender.exchange(ec.ECDH(), receiver)
    ikm = _hkdf(
        subscription.auth,
        shared,
        b"WebPush: info\x00" + subscription.p256dh + sender_public,
        32,
    )
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    record = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    header = salt + struct.pack("!IB", RECORD_SIZE, len(sender_public)) + sender_public
    return header + record


async def send(
    vapid: Vapid,
    subscription: Subscription,
    message: Mapping[str, Any],
    *,
    policy: AddressPolicy,
    urgency: str = "normal",
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Raises `SubscriptionGone` (remove it) or `PushError`."""
    body = encrypt(subscription, json.dumps(message, ensure_ascii=False).encode("utf-8"))
    headers = {
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(TTL_SECONDS),
        "Urgency": urgency,
        "Authorization": vapid.authorization(subscription.endpoint),
    }
    try:
        # Only the status counts: the body is never read.
        async with (
            asyncio.timeout(MAX_SECONDS),
            client_for(policy, transport) as client,
            client.stream(
                "POST", subscription.endpoint, content=body, headers=headers, timeout=TIMEOUT
            ) as response,
        ):
            status = response.status_code
    except TimeoutError as exc:
        raise PushError("the push service takes too long") from exc
    except BlockedAddress as exc:
        raise PushError(f"address not allowed: {exc.host}") from exc
    except httpx.HTTPError as exc:
        raise PushError(str(exc) or type(exc).__name__) from exc
    if status in GONE:
        raise SubscriptionGone(f"HTTP {status}")
    if not 200 <= status < 300:
        raise PushError(f"HTTP {status}")


def vapid_of(settings: Settings) -> Vapid | None:
    """The instance's key pair, derived from the master key; None without one."""
    if not settings.master_key:
        return None
    subject = settings.public_url or "mailto:webpush@trameo.invalid"
    return Vapid.from_master_key(parse_master_key(settings.master_key), subject)
