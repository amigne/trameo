"""Outgoing webhooks: a JSON body sent to a URL a member chose, through the address guard,
optionally signed (#223; shared with the automation action, #214).

Signature: header `X-Trameo-Signature: t=<unix time>,v1=<hex>`, where `<hex>` is the
HMAC-SHA256, keyed with the secret, of `<unix time>.<body>`. The receiver recomputes it
over the raw body and refuses old times (replays).
"""

import asyncio
import hashlib
import hmac
import json
import time
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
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
# The whole exchange, however slowly the receiver answers.
MAX_SECONDS = 30.0
METHODS = ("POST", "PUT", "PATCH", "DELETE", "GET")
MAX_BODY = 256 * 1024
# The part of a response kept for the next steps.
MAX_REPLY = 64 * 1024
# Statuses worth trying again later: the receiver is busy or down.
TEMPORARY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})


class WebhookError(Exception):
    """The call failed; the message says why (for the member). `temporary`: worth retrying."""

    def __init__(self, message: str, *, temporary: bool = False, status: int | None = None):
        super().__init__(message)
        self.temporary = temporary
        self.status = status


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    # The response's JSON, else its text, cut to MAX_REPLY.
    body: Any


def parse_header_lines(text: str) -> dict[str, str]:
    """`Name: value` lines (blank lines skipped) into headers; raises ValueError."""
    headers: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        name, colon, value = line.partition(":")
        if not colon:
            raise ValueError("invalid_headers")
        headers[name.strip()] = value.strip()
    return check_headers(headers)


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
    """Sends the payload by POST; returns the response status (2xx). Raises `WebhookError`."""
    reply = await send_json(
        "POST", url, payload, policy=policy, headers=headers, secret=secret, transport=transport
    )
    return reply.status


async def send_json(
    method: str,
    url: str,
    payload: Any,
    *,
    policy: AddressPolicy,
    headers: Mapping[str, str] | None = None,
    secret: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Reply:
    """Sends the payload as JSON (none: an empty body); returns the 2xx reply. Redirects are
    not followed. Raises `WebhookError`."""
    body = (
        b""
        if payload is None
        else json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    if len(body) > MAX_BODY:
        raise WebhookError("the body is too large")
    # Not compressed: the size read is then the size kept.
    sent = {"Accept-Encoding": "identity", **(headers or {}), "User-Agent": USER_AGENT}
    if payload is not None:
        sent["Content-Type"] = "application/json"
    if secret:
        sent[SIGNATURE_HEADER] = sign(secret, body, int(time.time()))
    try:
        async with (
            asyncio.timeout(MAX_SECONDS),
            client_for(policy, transport) as client,
            client.stream(
                method, url, content=body or None, headers=sent, timeout=TIMEOUT
            ) as response,
        ):
            status = response.status_code
            content = await _read(response) if 200 <= status < 300 else b""
    except TimeoutError as exc:
        raise WebhookError("the receiver takes too long", temporary=True) from exc
    except BlockedAddress as exc:
        raise WebhookError(f"address not allowed: {exc.host}") from exc
    except httpx.HTTPError as exc:
        raise WebhookError(str(exc) or type(exc).__name__, temporary=True) from exc
    if not 200 <= status < 300:
        raise WebhookError(f"HTTP {status}", temporary=status in TEMPORARY_STATUSES, status=status)
    return Reply(status, _reply_body(content, response.headers.get("content-type", "")))


async def _read(response: httpx.Response) -> bytes:
    """The start of the reply, one byte more than what is kept when it is longer. A reply
    compressed all the same is uncompressed up to there; nothing of an unknown compression."""
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in ("identity", "gzip", "x-gzip", "deflate"):
        return b""
    machine = None if encoding == "identity" else zlib.decompressobj(wbits=47)  # gzip or zlib
    content = bytearray()
    async for chunk in response.aiter_bytes() if machine is None else response.aiter_raw():
        if machine is None:
            content += chunk
        else:
            try:
                content += machine.decompress(chunk, MAX_REPLY + 1 - len(content))
            except zlib.error:
                return b""
            if machine.eof:
                break
        if len(content) > MAX_REPLY:
            break
    return bytes(content[: MAX_REPLY + 1])


def _reply_body(content: bytes, media_type: str) -> Any:
    if "json" in media_type and len(content) <= MAX_REPLY:
        try:
            return json.loads(content)
        except ValueError:
            pass
    return content[:MAX_REPLY].decode("utf-8", errors="replace")
