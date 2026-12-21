"""Secrets of channel settings, sealed with the instance master key and stored as JSON.

Sealed with the context `notification-channel:<channel id>` (ADR 0032, #547): a secret
copied onto another channel does not open. Those sealed before 0.3.5 used the channel's
kind instead of its id; they are still read, and sealed again by a rotation."""

import base64
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from trameo.core.crypto import KeyBox, Sealed, Unreadable
from trameo.notifications.registry import DeliveryError


def channel_context(channel_id: UUID) -> str:
    return f"notification-channel:{channel_id}"


def kind_context(kind: str) -> str:
    """The context secrets were sealed with before 0.3.5."""
    return f"notification-channel:{kind}"


def sealed(value: object) -> bool:
    """Whether a value of a channel's settings is a sealed secret."""
    return isinstance(value, Mapping) and "master_id" in value and "data" in value


def seal(box: KeyBox, secret: str, channel_id: UUID) -> dict[str, str]:
    done = box.seal(secret, channel_context(channel_id))
    return {"master_id": done.master_id, "data": base64.b64encode(done.data).decode("ascii")}


def open_sealed(box: KeyBox, stored: Mapping[str, Any], channel_id: UUID, kind: str) -> str:
    """Raises `Unreadable` (or `ValueError`) when it does not open."""
    value = Sealed(str(stored.get("master_id")), base64.b64decode(stored.get("data", "")))
    try:
        return box.open(value, channel_context(channel_id))
    except Unreadable:
        return box.open(value, kind_context(kind))


def unseal(box: KeyBox, stored: Mapping[str, Any] | None, channel_id: UUID, kind: str) -> str:
    """Raises `DeliveryError` when the secret can no longer be read (master key changed)."""
    if not stored:
        raise DeliveryError("the settings can no longer be read; enter them again")
    try:
        return open_sealed(box, stored, channel_id, kind)
    except (Unreadable, ValueError) as exc:
        raise DeliveryError("the settings can no longer be read; enter them again") from exc
