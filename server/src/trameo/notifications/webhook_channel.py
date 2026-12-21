"""Generic webhook channel (#223): each notification, or digest, is sent as JSON by POST to
a URL the member chooses, optionally signed (see `trameo.core.webhooks`).

Payload, version 1:

    {"version": 1, "kind": "notification" | "digest", "sent_at": "<ISO 8601>",
     "recipient": {"id": "<uuid>"},
     "notifications": [{"event_type", "title", "body", "severity", "link", "page_id",
                        "workspace_id", "created_at"}]}

With "title and link only", `body` is empty. The URL, headers and secret are sealed.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from trameo.core.crypto import KeyBox
from trameo.core.network import AddressPolicy
from trameo.core.webhooks import WebhookError, check_headers, check_url, post_json
from trameo.notifications.registry import (
    WEBHOOK,
    ChannelKind,
    DeliveryError,
    Message,
    Recipient,
)
from trameo.notifications.sealed import seal, unseal

VERSION = 1
MAX_SECRET = 200


def payload(
    recipient: Recipient, messages: list[Message], digest: bool, title_only: bool
) -> dict[str, Any]:
    def one(m: Message) -> dict[str, Any]:
        return {
            "event_type": m.event_type,
            "title": m.title,
            "body": "" if title_only else m.body,
            "severity": m.severity,
            "link": m.link,
            "page_id": None if m.page_id is None else str(m.page_id),
            "workspace_id": None if m.workspace_id is None else str(m.workspace_id),
            "created_at": None if m.created_at is None else m.created_at.isoformat(),
        }

    return {
        "version": VERSION,
        "kind": "digest" if digest and len(messages) > 1 else "notification",
        "sent_at": datetime.now(UTC).isoformat(),
        "recipient": {"id": str(recipient.user_id)},
        "notifications": [one(m) for m in messages],
    }


def webhook_kind(
    box: KeyBox | None,
    policy: AddressPolicy,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ChannelKind:
    """Unavailable without a master key (the settings are sealed with it)."""

    def configure(
        incoming: Mapping[str, Any], previous: Mapping[str, Any], channel_id: UUID
    ) -> dict[str, Any]:
        if box is None:
            raise ValueError("no_master_key")
        out: dict[str, Any] = dict(previous)
        url = incoming.get("url")
        if isinstance(url, str) and url.strip():
            url = check_url(url)
            out["url"] = seal(box, url, channel_id)
            parts = urlsplit(url)
            out["summary"] = f"{parts.scheme}://{parts.hostname}"
        elif "url" not in out:
            raise ValueError("invalid_url")
        if "headers" in incoming:
            headers = incoming["headers"]
            if not isinstance(headers, Mapping):
                raise ValueError("invalid_headers")
            checked = check_headers(headers)
            out["headers"] = seal(box, json.dumps(checked), channel_id) if checked else None
            out["header_names"] = sorted(checked)
        if "secret" in incoming:
            secret = incoming["secret"]
            if secret is None or secret == "":
                out["secret"] = None
            elif not isinstance(secret, str) or len(secret) > MAX_SECRET:
                raise ValueError("invalid_secret")
            else:
                out["secret"] = seal(box, secret, channel_id)
        if "title_only" in incoming:
            out["title_only"] = bool(incoming["title_only"])
        out.setdefault("title_only", False)
        return out

    def describe(config: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "summary": config.get("summary", ""),
            "title_only": bool(config.get("title_only", False)),
            "header_names": list(config.get("header_names") or []),
            "signed": bool(config.get("secret")),
        }

    async def deliver(
        recipient: Recipient,
        config: Mapping[str, Any],
        messages: list[Message],
        digest: bool,
        channel_id: UUID,
    ) -> None:
        if box is None:
            raise DeliveryError("no master key on this server")

        def opened(name: str) -> str:
            return unseal(box, config.get(name), channel_id, WEBHOOK)

        url = opened("url")
        headers = json.loads(opened("headers")) if config.get("headers") else {}
        secret = opened("secret") if config.get("secret") else None
        body = payload(recipient, messages, digest, bool(config.get("title_only", False)))
        try:
            await post_json(
                url, body, policy=policy, headers=headers, secret=secret, transport=transport
            )
        except WebhookError as exc:
            raise DeliveryError(str(exc)[:500]) from exc

    return ChannelKind(
        WEBHOOK,
        "Webhook",
        deliver if box is not None else None,
        supports_digest=True,
        configure=configure,
        describe=describe,
    )
