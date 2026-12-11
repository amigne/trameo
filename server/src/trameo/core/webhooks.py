"""Outgoing webhooks: a JSON body sent by POST to a URL a member chose, through the address
guard, optionally signed (#223; shared with the automation action, #214).

Signature: header `X-Trameo-Signature: t=<unix time>,v1=<hex>`, where `<hex>` is the
HMAC-SHA256, keyed with the secret, of `<unix time>.<body>`. The receiver recomputes it
over the raw body and refuses old times (replays).
"""

import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from trameo.core.network import AddressPolicy, BlockedAddress, client_for

SIGNATURE_HEADER = "X-Trameo-Signature"
USER_AGENT = "Trameo-Webhook/1"
MAX_URL = 2000
MAX_HEADERS = 10
# Headers the sender sets itself.
RESERVED_HEADERS = frozenset(
    {"content-type", "content-length", "host", "user-agent", SIGNATURE_HEADER.lower()}
)
TIMEOUT = httpx.Timeout(10.0)


class WebhookError(Exception):
    """The call failed; the message says why (for the member)."""


def check_url(url: str) -> str:
    url = url.strip()
    parts = urlsplit(url)
    if len(url) > MAX_URL or parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("invalid_url")
    if parts.username or parts.password:
        raise ValueError("invalid_url")
    return url


def check_headers(headers: Mapping[str, Any]) -> dict[str, str]:
    """Extra headers (an API key for the receiver…): names a sender may set, plain values."""
    out: dict[str, str] = {}
    if len(headers) > MAX_HEADERS:
        raise ValueError("invalid_headers")
    for name, value in headers.items():
        key = str(name).strip()
        if (
            not key
            or not all(c.isalnum() or c in "-_" for c in key)
            or key.lower() in RESERVED_HEADERS
            or not isinstance(value, str)
            or any(c in value for c in "\r\n")
            or len(value) > 1000
        ):
            raise ValueError("invalid_headers")
        out[key] = value
    return out


def sign(secret: str, body: bytes, timestamp: int) -> str:
    digest = hmac.new(
        secret.encode("utf-8"), str(timestamp).encode("ascii") + b"." + body, hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify(secret: str, body: bytes, header: str, *, now: int, tolerance: int = 300) -> bool:
    """What a receiver does (used by the tests and shown in the documentation)."""
    fields = dict(part.split("=", 1) for part in header.split(",") if "=" in part)
    try:
        timestamp = int(fields.get("t", ""))
    except ValueError:
        return False
    if abs(now - timestamp) > tolerance:
        return False
    return hmac.compare_digest(sign(secret, body, timestamp), header)


async def post_json(
    url: str,
    payload: Mapping[str, Any],
    *,
    policy: AddressPolicy,
    headers: Mapping[str, str] | None = None,
    secret: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """Sends the payload; returns the response status (2xx). Redirects are not followed.
    Raises `WebhookError`."""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    sent = {
        **(headers or {}),
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    if secret:
        sent[SIGNATURE_HEADER] = sign(secret, body, int(time.time()))
    try:
        async with client_for(policy, transport) as client:
            response = await client.post(url, content=body, headers=sent, timeout=TIMEOUT)
    except BlockedAddress as exc:
        raise WebhookError(f"address not allowed: {exc.host}") from exc
    except httpx.HTTPError as exc:
        raise WebhookError(str(exc) or type(exc).__name__) from exc
    if not 200 <= response.status_code < 300:
        raise WebhookError(f"HTTP {response.status_code}")
    return response.status_code
