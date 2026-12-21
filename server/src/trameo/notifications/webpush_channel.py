"""Web Push channel (#222): one channel per browser or installed app that a member turns
on. The subscription (endpoint and keys) is sealed; members see the device's name and its
push service. A subscription the push service says is gone is removed."""

import hashlib
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from trameo.core.crypto import KeyBox
from trameo.core.i18n import speaking, tr
from trameo.core.network import AddressPolicy
from trameo.core.webpush import PushError, Subscription, SubscriptionGone, Vapid, b64url, send
from trameo.notifications.registry import (
    WEBPUSH,
    ChannelGone,
    ChannelKind,
    DeliveryError,
    Message,
    Recipient,
)
from trameo.notifications.sealed import seal, unseal

URGENCY = {"low": "low", "normal": "normal", "high": "high", "urgent": "high"}
ORDER = ("low", "normal", "high", "urgent")


def endpoint_hash(endpoint: str) -> str:
    """Lets a browser recognise its own channel without the server showing the endpoint."""
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()[:32]


def push_message(messages: list[Message], language: str) -> dict[str, Any]:
    """What the service worker shows: a title, a body, the page to open."""
    if len(messages) == 1:
        m = messages[0]
        return {
            "title": m.title,
            "body": m.body,
            "link": m.link,
            "severity": m.severity,
            "tag": None if m.page_id is None else f"page:{m.page_id}",
        }
    with speaking(language):
        title = tr("{count} notifications", count=len(messages))
    return {
        "title": title,
        "body": "\n".join(f"• {m.title}" for m in messages)[:1500],
        "link": next((m.link for m in messages if m.link), None),
        "severity": max((m.severity for m in messages), key=ORDER.index),
        "tag": None,
    }


def webpush_kind(
    vapid: Vapid | None,
    box: KeyBox | None,
    policy: AddressPolicy,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ChannelKind:
    """Unavailable without a master key (it gives the VAPID key and seals subscriptions)."""

    def configure(
        incoming: Mapping[str, Any], previous: Mapping[str, Any], channel_id: UUID
    ) -> dict[str, Any]:
        if box is None or vapid is None:
            raise ValueError("no_master_key")
        out: dict[str, Any] = dict(previous)
        endpoint = incoming.get("endpoint")
        if endpoint is not None or not previous:
            if not all(isinstance(incoming.get(k), str) for k in ("endpoint", "p256dh", "auth")):
                raise ValueError("invalid_subscription")
            sub = Subscription.parse(incoming["endpoint"], incoming["p256dh"], incoming["auth"])
            out["subscription"] = seal(
                box, f"{sub.endpoint}\n{b64url(sub.p256dh)}\n{b64url(sub.auth)}", channel_id
            )
            out["service"] = urlsplit(sub.endpoint).hostname or ""
            out["endpoint_hash"] = endpoint_hash(sub.endpoint)
        return out

    def describe(config: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "summary": config.get("service", ""),
            "endpoint_hash": config.get("endpoint_hash", ""),
        }

    async def deliver(
        recipient: Recipient,
        config: Mapping[str, Any],
        messages: list[Message],
        digest: bool,
        channel_id: UUID,
    ) -> None:
        if box is None or vapid is None:
            raise DeliveryError("no master key on this server")
        opened = unseal(box, config.get("subscription"), channel_id, WEBPUSH)
        endpoint, p256dh, auth = opened.split("\n")
        sub = Subscription.parse(endpoint, p256dh, auth)
        message = push_message(messages, recipient.language)
        try:
            await send(
                vapid,
                sub,
                message,
                policy=policy,
                urgency=URGENCY.get(message["severity"], "normal"),
                transport=transport,
            )
        except SubscriptionGone as exc:
            raise ChannelGone(str(exc)) from exc
        except PushError as exc:
            raise DeliveryError(str(exc)[:500]) from exc

    return ChannelKind(
        WEBPUSH,
        "Web Push",
        deliver if vapid is not None and box is not None else None,
        supports_digest=True,
        configure=configure,
        describe=describe,
    )
